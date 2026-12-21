const el=id=>document.getElementById(id);
const editor=el('src'), gutter=el('lineNumbers').firstElementChild;
function caret(){
 const before=editor.value.slice(0,editor.selectionStart);
 el('cursorInfo').textContent='Ln '+before.split('\n').length+' · Col '+(before.length-before.lastIndexOf('\n'));
}
function redraw(){
 gutter.textContent=editor.value.split('\n').map((_,i)=>i+1).join('\n');
 gutter.style.transform='translateY(-'+editor.scrollTop+'px)';
 caret();
}
editor.addEventListener('scroll',()=>gutter.style.transform='translateY(-'+editor.scrollTop+'px)');
editor.addEventListener('input',redraw);
for(const event of ['keyup','click','select','focus'])editor.addEventListener(event,caret);
el('copyProgram').onclick=async function(){
 try{await navigator.clipboard.writeText(editor.value);this.textContent='Copied ✓'}
 catch{editor.select();this.textContent='Selected'}
 setTimeout(()=>this.textContent='Copy source',1600);
};
redraw();
let imported=null;
if(location.hash==='#from-home'){
 try{
  const item=JSON.parse(sessionStorage.getItem('rootbit.case'));
  if(typeof item?.source==='string'&&typeof item.fixture==='string'){
   imported=item;
   editor.value=item.source;
   el('fixture').value=item.fixture;
   el('fixture').closest('details').open=true;
   el('tab').value='debug';el('example').add(new Option('From homepage'));el('example').selectedIndex=el('example').options.length-1;
   for(const id of ['compact','fast','live','paired'])el(id).checked=false;
   el('live').disabled=el('paired').disabled=true;
   redraw();
   sessionStorage.removeItem('rootbit.case');
   history.replaceState(null,'',location.pathname+location.search);
  }
 }catch{}
}
function stepTo(index){
  const steps=result?.trace?.steps||[];
  const i=Math.max(0,Math.min(index,steps.length-1));
  const frame=steps[i];
  el('cursor').max=Math.max(0,steps.length-1);
  el('cursor').value=i;
  el('prev').disabled=i===0;
  el('next').disabled=i>=steps.length-1;
  el('position').textContent=frame?(i+1)+' / '+steps.length:'';
  el('registers').replaceChildren();
  el('frame').textContent=frame?'PC '+frame.pc+' · '+frame.section+'\n'+frame.instruction:
    result?.caseError||'Compile a program with a test case to inspect its trace.';
  el('debugNote').textContent=frame?'Local registers before each instruction. Green marks changes from the previous step.'+
    (steps.length===4096?' Trace limited to the first 4,096 instructions.':''):'';
  if(frame)frame.registers.forEach((value,k)=>{
    const cell=document.createElement('div');
    cell.textContent='r'+k+' · '+value;
    if(i && steps[i-1].registers[k]!==value)cell.className='changed';
    el('registers').append(cell);
  });
}
el('cursor').oninput=()=>stepTo(+el('cursor').value);
el('prev').onclick=()=>stepTo(+el('cursor').value-1);
el('next').onclick=()=>stepTo(+el('cursor').value+1);
el('resetStep').onclick=()=>stepTo(0);
const worker=new Worker('/compiler.js?v=34');
const examples=[{source:el('src').value,fixture:el('fixture').value}];
let result,version=0,ready=false,vm,timer;
function measure(){
  if(!result.wire)return;
  if(!vm){
    vm=new Worker('/measure.js');
    vm.onmessage=({data})=>{
      if(data.id!==version)return;
      clearTimeout(timer);
      el('measured').textContent=data.cu??'—';
      el('vmstatus').textContent=data.error||('LiteSVM 0.18.1 · '+(data.matched?'writable account data matches local execution':'local simulation'));
      if(data.error)status('Simulation failed · '+data.error,true);
      if(data.reset){vm.terminate();vm=null}
    };
    vm.onerror=()=>{clearTimeout(timer);el('vmstatus').textContent='Could not start LiteSVM.';vm.terminate();vm=null};
  }
  el('vmstatus').textContent='Simulating in LiteSVM…';
  vm.postMessage({id:version,elf:result.elf,wire:result.wire,expected:result.writes});
  timer=setTimeout(()=>{vm.terminate();vm=null;el('vmstatus').textContent='LiteSVM timed out. Compile to retry.'},45000);
}
function status(msg,bad=false){
  el('status').textContent=msg;
  el('status').className=bad?'error':'';
}
function clear(){
  el('debugger').hidden=true;
  clearTimeout(timer);el('vmstatus').textContent='';el('measured').textContent='—';
  version++;result=null;el('save').disabled=true;
  for(const key of ['stack','cu','bytes'])el(key).textContent='—';
  el('output').textContent='';el('chart').replaceChildren();
  status(ready?'Edited · compile to refresh':'Loading Python and Rootbit…');
}
function show(){
  const key=el('tab').value,chart=el('chart'),out=el('output');
  el('debugger').hidden=key!=='debug';
  if(key==='debug'){chart.hidden=true;out.style.display='none';stepTo(0);return;}
  chart.hidden=key!=='trace';out.style.display=chart.hidden?'block':'none';
  if(!result)return;
  if(chart.hidden){
    out.textContent=typeof result[key]==='string'?result[key]:JSON.stringify(result[key],null,2);
    return;
  }
  chart.replaceChildren();
  if(!result.trace){chart.textContent=result.caseError||'Enter a test case to see the local profile.';return}
  const entries=Object.entries(result.trace.by_section).sort((a,b)=>b[1]-a[1]);
  for(const [label,value] of entries){
    const row=document.createElement('div'),number=document.createElement('span'),bar=document.createElement('div');
    row.className='legend';row.textContent=label;number.textContent=value;row.append(number);
    bar.className='bar';bar.style.width=100*value/entries[0][1]+'%';chart.append(row,bar);
  }
  const state=document.createElement('code');
  state.textContent=JSON.stringify(result.trace.state,(_,v)=>typeof v==='number'&&!Number.isSafeInteger(v)?'see local CLI for exact u64':v);
  chart.append(state);
}
function build(){
  if(!ready)return;
  clear();status('Compiling…');
  worker.postMessage({id:version,source:el('src').value,fixture:el('fixture').value,compact:el('compact').checked,fast:el('fast').checked,live:el('live').checked,paired:el('paired').checked});
}
worker.onmessage=({data})=>{
  if(data.ready){
    const claim=JSON.parse(data.fixture);
    Object.assign(claim.inputs,{op:2,a:2500000000,b:5000000000,c:3000000000,d:1000000000000});
    examples.push(data,data.portfolio,data.fees,data.orders,{source:data.source,fixture:JSON.stringify(claim,null,2)},data.quotes);ready=true;el('build').disabled=false;el('example').disabled=false;
    if(imported){
      examples.push(imported);

      el('example').selectedIndex=examples.length-1;
      build();
      return;
    }
    if(['#fees','#portfolio','#orders','#claim','#quotes'].includes(location.hash)){el('example').selectedIndex={'#quotes':6,'#claim':5,'#fees':3,'#orders':4,'#portfolio':2}[location.hash];el('example').onchange()}else build();
    return;
  }
  if(data.id!==undefined&&data.id!==version)return;
  if(data.error){status(ready?data.error:'Compiler unavailable. Copy your work before reloading.',true);return}
  result=JSON.parse(data.result);measure();
  el('cu').textContent=result.trace?.local_cu??'—';
  el('bytes').textContent=result.profile.elf_bytes;
  el('stack').textContent=result.profile.stack_bytes;
  el('save').disabled=false;
  status(result.caseError?'Compiled · test failed · '+result.caseError:result.trace?.status?'Compiled · status '+result.trace.status:'Compiled locally',!!result.caseError);
  show();
};
worker.onerror=()=>status('Could not load the compiler. Reload to retry.',true);
el('example').disabled=true;
el('example').onchange=()=>{
  if(el('example').selectedIndex===5){
    for(const id of ['compact','fast','live','paired']){el(id).checked=true;el(id).disabled=false}
  }
  const item=examples[el('example').selectedIndex];el('src').value=item.source;el('fixture').value=item.fixture;redraw();build();
};
el('src').oninput=el('fixture').oninput=el('compact').onchange=el('fast').onchange=el('live').onchange=el('paired').onchange=e=>{if(e.target===el('paired')&&e.target.checked)el('live').checked=true;el('live').disabled=!el('compact').checked||!el('fast').checked;el('paired').disabled=el('live').disabled;if(el('live').disabled)el('live').checked=false;if(!el('live').checked)el('paired').checked=false;clear()};
el('build').onclick=build;el('tab').onchange=show;
el('save').onclick=()=>{
  if(!result)return;
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([Uint8Array.from(atob(result.elf),x=>x.charCodeAt(0))]));
  a.download='program.so';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
document.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();build()}};
show();
