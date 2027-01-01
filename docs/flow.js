(()=>{
 const bar=document.createElement('div');
 bar.className='flow-track';document.body.append(bar);
 const end=document.querySelector('.endmark'),meter=document.querySelector('.meter');
 if(meter){
  const update=()=>{
   const n=Number(document.querySelector('.examples [aria-pressed=true]').textContent.replace(',',''));
   meter.style.setProperty('--fill',n>10000?'100%':Math.max(.75,n*.0098)+'%');
   meter.style.setProperty('--tone',n>10000?'#ffc68a':'#8fffc0');
  };
  document.querySelector('.examples').addEventListener('click',update);
  update();
 }
 let frame=0;
 const reduce=matchMedia('(prefers-reduced-motion:reduce)');
 function paint(){
   frame=0;
   const distance=document.documentElement.scrollHeight-innerHeight;
   bar.style.transform='scaleX('+(distance>0?Math.max(0,Math.min(scrollY/distance,1)):0)+')';
   if(end)end.style.setProperty('--shift',reduce.matches||document.getElementById('motion')?.getAttribute('aria-label')==='Play animation'?'0px':(Math.min(innerHeight,end.getBoundingClientRect().top)*.09-36)+'px');
 }
 function schedule(){if(!frame)frame=requestAnimationFrame(paint)}
 addEventListener('scroll',schedule,{passive:true});addEventListener('resize',schedule);paint();
})();

// A single directory drives search and the navigation at the end of every page.
(() => {
 const sections = [
   ['Build', [['/docs/','Documentation'],['/learn/','Learn Rootbit'],['/playground/','LiteSVM playground'],['/playground/wasm/','WebAssembly playground'],['/packages/','Packages']]],
   ['Inspect', [['/verification/','Verification'],['/benchmarks/','Benchmarks'],['/settlement/','Settlement replays'],['/cloud/','Compare builds'],['/explore/','Observatory']]],
   ['Project', [['/4.0/','Version 4.0'],['/releases/','Release notes'],['/builders/','Built with Rootbit'],['/mint/','Rootbits'],['/community-token/','Community token'],['/beta/cli/','CLI study']]]
 ];
 const searchLabels = {
   '/verification/':'Verification and proofs',
   '/playground/':'LiteSVM playground and step debugger',
   '/benchmarks/':'Benchmarks · Compute units and ELF size',
   '/settlement/':'Historical settlement benchmarks and replays'
 };
 const more = [
   ['/','Rootbit home'],['/beta/','Browser challenge · Paused'],['/docs/#install','Install the compiler'],
   ['/docs/#types','Types and account constraints'],['/docs/#test','Test a program'],
   ['/playground/#fees','Example · Fee limits'],['/playground/#orders','Example · Order book'],
   ['/docs/#examples','TypeScript client examples'],['/docs/#verify','Proof assumptions'],
   ['/verification/#vault','Interactive vault check'],['/benchmarks/#claim','Receipt claim comparison'],
   ['/benchmarks/#stress','Signed DeFi operations'],['/playground/#portfolio','Example · Checked portfolio'],
   ['https://github.com/SrMessiSOL/rootbit/blob/main/LANGUAGE.md','Language reference ↗']
 ];
 function element(tag, label, parent) {
   const node=document.createElement(tag);
   node.textContent=label;
   parent.append(node);
   return node;
 }
 function link(parent,[href,label]){
   const a=element('a',label,parent);
   a.href=href;
   if(location.pathname===href)a.setAttribute('aria-current','page');
   return a;
 }
 const directory=document.createElement('div');
 directory.className='rb-directory';
 directory.setAttribute('role','navigation');
 directory.setAttribute('aria-label','Site directory');
 const bottom=document.querySelector('body > .bottom');
 document.body.insertBefore(directory,bottom);
 // A single, descriptive next step for each section. Keep existing links usable without JS.
 const next = {
   '/docs/':['/playground/#fees','Run a program','Try a fee limit and inspect the account state.','trace'],
   '/playground/':['/benchmarks/','Compare recorded runs','Explore compute units and program sizes.','bars'],
   '/benchmarks/':['/verification/','Explore verification','See which properties the proofs cover.','loop'],
   '/verification/':['/docs/','Read the language guide','Follow a constraint from source to execution.','book'],
   '/settlement/':['/playground/','Open the playground','Inspect a program one instruction at a time.','trace'],
   '/playground/wasm/':['/playground/','Try LiteSVM','Step through a program and inspect its state.','trace'],
   '/learn/':['/playground/wasm/','Compile in your browser','Build a program and download its ELF.','trace'],
   '/packages/':['/docs/','Read the language guide','Install the compiler and test a program.','book'],
   '/builders/':['/explore/','Visit the Observatory','Inspect the evidence behind deployment records.','bars'],
   '/explore/':['/builders/','Built with Rootbit','Explore projects from the community.','loop'],
   '/releases/':['/4.0/','Explore version 4.0','Read the guide and inspect recorded measurements.','book'],
   '/4.0/':['/verification/','Explore verification','Inspect the assumptions behind each proof.','loop'],
   '/cloud/':['/docs/','Build locally','Follow the compiler installation guide.','book'],
   '/beta/':['/learn/','Learn Rootbit','Walk through a program without a wallet.','book'],
   '/beta/cli/':['/docs/','Read the language guide','Explore the compiler and test commands.','book'],
   '/community-token/':['/builders/','Meet the builders','Discover projects built with Rootbit.','loop']
 };
 const step=next[location.pathname];
 if(step){
   const [url,label,detail,symbol]=step;
   const strip=document.querySelector('.flow-end')||document.createElement('div');
   if(!strip.isConnected)directory.before(strip);
   strip.className='flow-end rb-next';
   const action=link(strip,[url,'']);
   strip.replaceChildren(action);
   const caption=element('span','',action);
   element('small','Continue exploring',caption);
   element('strong',label,caption);
   element('span',detail,caption);
   const ns='http://www.w3.org/2000/svg';
   const figure=document.createElementNS(ns,'svg');
   const use=document.createElementNS(ns,'use');
   use.setAttribute('href','/flow.svg#'+symbol);
   figure.setAttribute('viewBox','0 0 300 112');
   figure.setAttribute('aria-hidden','true');
   figure.append(use);
   action.append(figure);
   element('i','→',action).setAttribute('aria-hidden','true');
 }
 for(const anchor of document.querySelectorAll('body>nav a')){
   if(anchor.getAttribute('href')===location.pathname)anchor.setAttribute('aria-current','page');
 }
 const intro=element('div','',directory);
 const home=link(intro,more[0]);
 home.textContent='Rootbit';
 const mark=document.createElement('img');
 mark.src='/mark.svg';mark.alt='';mark.width=34;mark.height=28;
 home.prepend(mark);
 const launch=element('button','Search site',intro);
 for(const [title,items] of sections){
   const column=element('div','',directory);
   element('strong',title,column);
   for(const item of items)link(column,item);
 }
 const search=document.getElementById('finder')||document.createElement('dialog');
 search.id='finder';
 search.setAttribute('aria-label','Search Rootbit');
 if(!search.isConnected)document.body.append(search);
 const head=element('div','',search);
 const input=element('input','',head);
 input.type='search';
 input.placeholder='Search pages and examples';
 input.setAttribute('aria-label','Search pages and examples');
 const countLabel=element('span','',head);
 countLabel.className='rb-count';
 countLabel.setAttribute('role','status');
 const close=element('button','Esc',head);
 close.setAttribute('aria-label','Close search');
 close.onclick=()=>search.close();
 const facets=element('div','',search);
 facets.className='rb-facets';
 facets.setAttribute('role','group');
 facets.setAttribute('aria-label','Filter search results');
 let category='All';
 for(const title of ['All',...sections.map(([title])=>title),'Shortcuts']){
   const button=element('button',title,facets);
   button.type='button';
   button.onclick=()=>{category=title;filter()};
 }
 const results=element('div','',search);
 results.id='resultsList';
 const entries=[];
 for(const [title,items] of [...sections,['Shortcuts',more]]){
   for(const item of items){
     const a=link(results,[item[0],searchLabels[item[0]] || item[1]]);
     a.dataset.category=title;
     const name=element('strong','',a);
     name.append(a.firstChild);
     const ns='http://www.w3.org/2000/svg';
     const icon=document.createElementNS(ns,'svg');
     icon.setAttribute('viewBox','0 0 300 112');
     icon.setAttribute('aria-hidden','true');
     const shape=document.createElementNS(ns,'use');
     const section=item[0].split('/')[1];
     const symbol=({docs:'book',learn:'book',benchmarks:'bars',explore:'bars',playground:'trace',verification:'loop'})[section]||({Build:'trace',Inspect:'bars',Project:'loop',Shortcuts:'book'})[title];
     shape.setAttribute('href','/flow.svg#'+symbol);
     icon.append(shape);
     a.prepend(icon);
     element('span',title,a);
     entries.push(a);
   }
 }
 const message=element('p','',results);
 message.setAttribute('role','status');
 const hint=element('div','↑ ↓   Navigate       Enter   Open',search);
 hint.className='rb-hint';
 function filter(){
   const terms=input.value.toLowerCase().trim().split(/\s+/);
   for(const button of facets.children)button.setAttribute('aria-pressed',String(category===button.textContent));
   let count=0;
   for(const a of entries){
     const label=(a.textContent+' '+a.dataset.category+' '+a.pathname+' '+a.hash).toLowerCase();
     a.hidden=(category!=='All'&&a.dataset.category!==category)||!terms.every(term=>label.includes(term));
     if(!a.hidden)count++;
   }
   countLabel.textContent=count===1?'1 result':count+' results';
   message.textContent=count?'':category==='All'?'No matches. Try “fees”, “docs” or “playground”.':'No matches in '+category+'. Select All to search the entire site.';
   message.hidden=Boolean(count);
   results.scrollTop=0;
 }
 function open(){
   if(document.querySelector('dialog[open]'))return;
   document.dispatchEvent(new Event('rootbit:search'));
   category='All';input.value='';filter();search.showModal();input.focus();
 }
 const buttons=[launch,document.querySelector('#searchOpen')];
 if(!buttons[1]){
   const band=document.querySelector('.flow-band');
   if(band){
     const button=element('button','Search',band);
     button.className='rb-find';
     button.setAttribute('aria-label','Search site');
     buttons.push(button);
   }
 }
 for(const button of buttons.filter(Boolean)){
   button.onclick=open;
   button.setAttribute('aria-haspopup','dialog');
   button.setAttribute('aria-controls','finder');
 }
 document.addEventListener('keydown',e=>{
   if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!e.altKey){
     e.preventDefault();open();
   }
 });
 input.oninput=filter;
 search.onclick=e=>{
   const target=e.target.closest('a');
   if(e.target===search||target)search.close();
   if(!target||e.defaultPrevented||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
   if(location.pathname!=='/playground/'||target.pathname!==location.pathname)return;
   const example=document.getElementById('example');
   const index={'#fees':3,'#orders':4,'#portfolio':2}[target.hash];
   // Before startup the playground reads the fragment when it becomes ready.
   if(index===undefined||!example||example.disabled)return;
   if(example.selectedIndex!==index){
     example.selectedIndex=index;
     example.dispatchEvent(new Event('change',{bubbles:true}));
   }
 };
 search.onkeydown=e=>{
   const shown=entries.filter(a=>!a.hidden);
   if(e.target===input&&e.key==='Enter'){e.preventDefault();shown[0]?.click();return}
   if(e.target.closest('.rb-facets')||!shown.length||!['ArrowUp','ArrowDown'].includes(e.key))return;
   e.preventDefault();
   const index=shown.indexOf(e.target);
   if(e.key==='ArrowDown')shown[(index+1)%shown.length].focus();
   else if(index===0)input.focus();
   else shown[index<0?shown.length-1:index-1].focus();
 };
})();
