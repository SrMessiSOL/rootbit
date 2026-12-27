const el=id=>document.getElementById(id);
const editor=el('src'), gutter=el('lineNumbers').firstElementChild;
const ink=el('colors'),pane=el('desk'),split=el('split');
let problem=0;
function syncScroll(){
 gutter.style.transform='translateY(-'+editor.scrollTop+'px)';
 ink.scrollTop=editor.scrollTop;
 ink.scrollLeft=editor.scrollLeft;
}
function paint(){
 editor.classList.remove('painted');
 ink.replaceChildren();
 if(editor.value.length>16384)return;
 const frag=document.createDocumentFragment();
 const re=/(\/\/.*|#.*|\b(?:program|input|type|account|mut|owned|require|let|accept|const|if|else|return|fn|reject|signer|match|for|in|state|struct|enum)\b|\b(?:u8|u16|u32|u64|u128|bool|[A-Z]\w*)\b|\b\d+\b|[=><+*\/:-])/g;
 editor.value.split('\n').forEach((line,i)=>{
  const row=document.createElement('span');
  if(problem===i+1)row.className='badline';
  let start=0;
  for(const m of line.matchAll(re)){
   const token=document.createElement('span'),v=m[0];
   token.className=/^(#|\/\/)/.test(v)?'comment':/^\d/.test(v)?'num':/^([A-Z]|u\d|bool)/.test(v)?'type':/^[a-z]/.test(v)?'kw':'op';
   token.textContent=v;row.append(line.slice(start,m.index),token);start=m.index+v.length;
  }
  row.append(line.slice(start));frag.append(row,'\n');
 });
 ink.append(frag);editor.classList.add('painted');syncScroll();
}
function diagnose(msg='',isSource=false){
 const box=el('diagnostic');box.replaceChildren();box.hidden=!msg;
 const match=isSource&&String(msg).trim().split('\n').pop().match(/\bline\s+(\d+)\b/i);
 problem=match&&+match[1]<=editor.value.split('\n').length?+match[1]:0;
 if(problem){
  const button=document.createElement('button');button.textContent='Line '+problem;
  button.onclick=()=>{
   const lines=editor.value.split('\n');
   const from=lines.slice(0,problem-1).reduce((n,s)=>n+s.length+1,0);
   editor.focus();editor.setSelectionRange(from,from+lines[problem-1].length);
   editor.scrollTop=Math.max(0,(problem-3)*parseFloat(getComputedStyle(editor).lineHeight));syncScroll();
  };
  box.append(button);
 }
 box.append(String(msg));paint();
}
function inspect(){
 const box=el('inspectCase');box.replaceChildren();
 const raw=el('fixture').value.trim();
 if(!raw){box.textContent='No test case. Compile to inspect the generated program.';return}
 try{
  const test=JSON.parse(raw);
  if(!test||typeof test!=='object'||Array.isArray(test))throw Error('Expected a JSON object');
  for(const [key,label] of [['inputs','Inputs'],['accounts','Accounts'],['expect','Expected writes'],['status','Expected status']]){
   if(!(key in test))continue;
   const title=document.createElement('h2'),table=document.createElement('dl');
   title.textContent=label;
   function field(k,v){
    if(v&&typeof v==='object'){for(const [sub,value] of Object.entries(v))field(k?k+'.'+sub:sub,value);return}
    const row=document.createElement('div'),a=document.createElement('dt'),b=document.createElement('dd');
    a.textContent=k||key;b.textContent=typeof v==='number'&&!Number.isSafeInteger(v)?'See raw JSON':JSON.stringify(v);
    row.append(a,b);table.append(row);
   }
   field('',test[key]);box.append(title,table);
  }
  if(!box.childElementCount)box.textContent='Add inputs or accounts to the test case.';
 }catch(e){box.textContent='Test case · '+e.message}
}
function layout(n){
 const width=Math.min(68,Math.max(32,Math.round(n)));
 pane.style.setProperty('--split',width+'%');split.setAttribute('aria-valuenow',width);
}
split.onpointerdown=e=>{if(e.button===0)split.setPointerCapture(e.pointerId)};
split.onpointermove=e=>{
 if(!split.hasPointerCapture(e.pointerId))return;
 const r=pane.getBoundingClientRect();layout(100*(e.clientX-r.left-8)/r.width);
};
split.ondblclick=()=>layout(54);
split.onkeydown=e=>{
 const n=Number(split.getAttribute('aria-valuenow'));
 const keys={ArrowLeft:n-2,ArrowRight:n+2,Home:32,End:68,Enter:54};
 if(Object.hasOwn(keys,e.key)){e.preventDefault();layout(keys[e.key])}
};
editor.addEventListener('scroll',syncScroll);
el('fixture').addEventListener('input',inspect);
function caret(){
 const before=editor.value.slice(0,editor.selectionStart);
 el('cursorInfo').textContent='Ln '+before.split('\n').length+' · Col '+(before.length-before.lastIndexOf('\n'));
}
function redraw(){
 paint();inspect();
 gutter.textContent=editor.value.split('\n').map((_,i)=>i+1).join('\n');
 gutter.style.transform='translateY(-'+editor.scrollTop+'px)';
 caret();
}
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
   el('tab').value='debug';el('filename').textContent='fees.root';el('example').add(new Option('From homepage'));el('example').selectedIndex=el('example').options.length-1;
   for(const id of ['compact','fast','live','paired'])el(id).checked=false;
   el('live').disabled=el('paired').disabled=true;
   redraw();
   sessionStorage.removeItem('rootbit.case');
   history.replaceState(null,'',location.pathname+location.search);
  }
 }catch{}
}
// A strip of section runs shares the slider's instruction scale.
function drawSteps(){
  const steps=result?.trace?.steps||[];
  const map=el('stepMap');
  map.replaceChildren();
  map.hidden=!steps.length;
  const groups=[];
  for(const step of steps){
    const group=groups.at(-1);
    if(group && group.name===step.section)group.size++;
    else groups.push({name:step.section,size:1});
  }
  for(const group of groups){
    const segment=document.createElement('i');
    segment.style.flexGrow=group.size;
    map.append(segment);
  }
}
function stepTo(index){
  const steps=result?.trace?.steps||[];
  const i=Math.max(0,Math.min(index,steps.length-1));
  const frame=steps[i];
  lastStep=i;
  el('cursor').max=Math.max(0,steps.length-1);
  el('cursor').value=i;
  el('cursor').disabled=!frame;
  el('stepMap').style.setProperty('--position',100*i/Math.max(1,steps.length-1)+'%');
  el('cursor').setAttribute('aria-valuetext',frame?'Step '+(i+1)+' of '+steps.length+', '+frame.section:'No trace');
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
const worker=new Worker('/compiler.js?v=4.1.0-rc.1');
const examples=[{source:el('src').value,fixture:el('fixture').value}];
let lastStep=0;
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
  diagnose();
  el('debugger').hidden=true;
  clearTimeout(timer);el('vmstatus').textContent='';el('measured').textContent='—';
  version++;result=null;el('save').disabled=true;
  for(const key of ['stack','cu','bytes'])el(key).textContent='—';
  el('output').textContent='';el('chart').replaceChildren();
  status(ready?'Edited · compile to refresh':'Loading Python and Rootbit…');
}
const quickViews=document.querySelectorAll('.output-rail button');
for(const button of quickViews)button.onclick=()=>{
  el('tab').value=button.dataset.view;
  show();
  if(matchMedia('(max-width:900px)').matches)el('tab').closest('article').scrollIntoView({block:'start'});
};
function show(){
  const key=el('tab').value,chart=el('chart'),out=el('output');
  for(const button of quickViews)button.setAttribute('aria-pressed',String(button.dataset.view===key));
  el('inspectCase').hidden=key!=='case';
  el('debugger').hidden=key!=='debug';
  if(key==='case'){chart.hidden=true;out.style.display='none';inspect();return}
  if(key==='debug'){chart.hidden=true;out.style.display='none';drawSteps();stepTo(lastStep);return;}
  chart.hidden=key!=='trace';out.style.display=chart.hidden?'block':'none';
  if(!result)return;
  if(chart.hidden){
    const view=result[key]??result.clientError;
    out.textContent=typeof view==='string'?view:JSON.stringify(view,null,2);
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
let manualVersion=-1;
function action(detail){document.dispatchEvent(new CustomEvent('rootbit:action',{detail}))}
function build(manual=false){
  if(!ready)return;
  clear();
  if(el('fixture').value.trim()){
    try{JSON.parse(el('fixture').value)}
    catch(e){el('fixture').closest('details').open=true;diagnose('Test case · '+e.message);status('Invalid test case',true);return}
  }
  status('Compiling…');
  manualVersion=manual===true?version:-1;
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
  if(data.error){if(data.id===manualVersion)action("compile_error");if(ready)diagnose(data.error,true);status(ready?data.error:'Compiler unavailable. Copy your work before reloading.',true);return}
  lastStep=0;
  result=JSON.parse(data.result);
  if(data.id===manualVersion)action('compile_ok');
  if(result.caseError)diagnose(result.caseError);
  measure();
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
  el('filename').textContent=['quote','finance','portfolio','fees','orders','claim','quotes','fees'][el('example').selectedIndex]+'.root';
  const item=examples[el('example').selectedIndex];el('src').value=item.source;el('fixture').value=item.fixture;redraw();build();
};
el('src').oninput=el('fixture').oninput=el('compact').onchange=el('fast').onchange=el('live').onchange=el('paired').onchange=e=>{if(e.target===el('paired')&&e.target.checked)el('live').checked=true;el('live').disabled=!el('compact').checked||!el('fast').checked;el('paired').disabled=el('live').disabled;if(el('live').disabled)el('live').checked=false;if(!el('live').checked)el('paired').checked=false;clear()};
show();
el('build').onclick=()=>build(true);el('tab').onchange=show;
el('save').onclick=()=>{
  if(!result)return;
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([Uint8Array.from(atob(result.elf),x=>x.charCodeAt(0))]));
  a.download='program.so';a.click();action('elf_download');setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
document.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();build(true)}};
show();
