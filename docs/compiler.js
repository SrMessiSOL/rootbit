const base=new URL('./playground/wasm/',self.location.href).href;
async function boot(){
  importScripts(base+'pyodide.js');
  const py=await loadPyodide({indexURL:base});
  const bundle=await fetch('compiler.zip?v=4.1.0-rc.1');
  if(!bundle.ok) throw Error('Compiler bundle unavailable');
  py.unpackArchive(await bundle.arrayBuffer(),'zip');
  py.runPython(`
from rb.compiler import Compiler
from rb.language import Program
from rb.ir import encode
from rb.client import UnsupportedClient,interface,typed
from rb.profile import analyze
from rb.dev import simulate
from rb.fixture import pack,writable_state
import base64,json
def build(source,fixture,compact,fast,live,paired):
    if len(source.encode())>16384:raise ValueError("Source exceeds 16 KiB")
    metadata={}
    c=Compiler(Program(encode(source,metadata)))
    c.compact_errors=compact
    c.fast_returns=fast
    c.live_alloc=live or paired
    c.paired=paired
    c.adaptive=paired
    c.global_alloc=paired
    c.tuned=paired
    c.precision=paired
    c.compact_wide=paired
    c.fused=paired
    binary,listing=c.build()
    output=dict(assembly=listing,profile=analyze(c),elf=base64.b64encode(binary).decode())
    try:
        abi=interface(c.p,metadata)
    except UnsupportedClient as exc:
        output.update(idl=None,typescript=None,clientError=str(exc))
    else:
        output.update(idl=abi,typescript=typed(abi))
    if fixture.strip():
        try:
            case=json.loads(fixture)
            output['wire']=[base64.b64encode(x).decode() for x in pack(c.p,case)]
            trace=simulate(c,binary,case,step=True,trace_limit=4096)
            for frame in trace["steps"]:
                frame["registers"]=[str(v) for v in frame["registers"]]
            if trace["status"]==0:
                output["writes"]=[(k,base64.b64encode(b).decode()) for k,b in writable_state(c.p,trace["state"])]
            trace['state']={k:str(v) for k,v in trace['state'].items()}
            output['trace']=trace
        except Exception as e:
            output['caseError']=str(e)
    return json.dumps(output)
`);
  const build=py.globals.get("build");
  self.onmessage=({data})=>{
    try{
      const result=build(data.source,data.fixture,data.compact,Boolean(data.fast),Boolean(data.live),Boolean(data.paired));
      postMessage({id:data.id,result});
    }catch(e){postMessage({id:data.id,error:String(e)})}
  };
  postMessage({ready:true,quotes:{source:py.FS.readFile('quotes.root',{encoding:'utf8'}),fixture:py.FS.readFile('quotes.json',{encoding:'utf8'})},orders:{source:py.FS.readFile('orders.root',{encoding:'utf8'}),fixture:py.FS.readFile('orders.json',{encoding:'utf8'})},fees:{source:py.FS.readFile('fees.root',{encoding:'utf8'}),fixture:py.FS.readFile('fees.json',{encoding:'utf8'})},portfolio:{source:py.FS.readFile('portfolio.root',{encoding:'utf8'}),fixture:py.FS.readFile('portfolio.json',{encoding:'utf8'})},source:py.FS.readFile('finance.root',{encoding:'utf8'}),fixture:py.FS.readFile('case.json',{encoding:'utf8'})});
}
boot().catch(e=>postMessage({error:String(e)}));
