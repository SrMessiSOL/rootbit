// Cloudflare Worker for Rootbit. Bind D1 as DB. No source, inputs or identifiers.
const events = 'compile_ok compile_error elf_download install_copy github_click docs_view docs_play quote finance portfolio fees orders claim quotes'.split(' ')
const names = 'Quote|Wide finance|Checked portfolio|Fee limits|Order book|Receipt claim|Quote records'.split('|')
function html(content,status=200){
  return new Response(`<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Rootbit · Adoption</title><style>
body{margin:5% auto;padding:0 5%;max-width:960px;background:#fcf8ef;color:#003c2c;font:16px/1.55 system-ui}
h1{font-size:clamp(36px,6vw,66px);letter-spacing:-.06em;line-height:1.06;margin:22px 0}
small{font:13px monospace;color:#006748}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:28px 0}
article{background:#07362a;color:white;padding:20px;border-radius:12px}
strong{display:block;color:#93ffd0;font-size:34px}p{max-width:65ch}
button,input{padding:14px;border-radius:7px;border:1px solid #91ab9d;max-width:85%;margin:5px 0;font:inherit}
button{background:#003c2c;color:white;cursor:pointer}
div{display:grid;grid-template-columns:minmax(120px,1fr) 2fr 55px;gap:8px;align-items:center;padding:8px 0;border-bottom:1px solid #cedbd0}
i{height:9px;background:#008964;border-radius:4px}b{text-align:right}
</style><main><small>ROOTBIT &nbsp; / &nbsp; DEVELOPER ACTIVITY</small>${content}</main></html>`,{
    status,headers:{'Content-Type':'text/html;charset=UTF-8','Cache-Control':'no-store',
    'Referrer-Policy':'no-referrer','X-Robots-Tag':'noindex',
    'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"}})
}
const login='<h1>Adoption dashboard</h1><form method=post><label>Dashboard key<br><input type=password name=key required maxlength=64 autocomplete=current-password></label> <button>View metrics</button></form>'
export default {async fetch(req,env){
  const u=new URL(req.url)
  if(u.pathname==='/event'){
    if(req.method!=='POST'||req.headers.get('Origin')!=='https://rootbit.org'||Number(req.headers.get('Content-Length')||999)>32)return new Response(null,{status:403})
    const event=await req.text()
    if(!events.includes(event))return new Response(null,{status:400})
    await env.DB.prepare("INSERT INTO daily(day,event,total) VALUES(date('now'),?,1) ON CONFLICT(day,event) DO UPDATE SET total=total+1").bind(event).run()
    return new Response(null,{status:204,headers:{'Access-Control-Allow-Origin':'https://rootbit.org'}})
  }
  if(u.pathname!=='/')return new Response(null,{status:404})
  if(req.method==='GET')return html(login)
  if(req.method!=='POST'||req.headers.get('Origin')!==u.origin||Number(req.headers.get('Content-Length')||999)>200)return new Response(null,{status:403})
  const key=new URLSearchParams(await req.text()).get('key')||''
  if(!/^[a-f0-9]{64}$/.test(key)||!await env.DB.prepare('SELECT id FROM dashboard_access WHERE id=1 AND pass=?').bind(key).first())return html(login+'<p>Invalid dashboard key.</p>',403)
  const {results}=await env.DB.prepare("SELECT day,event,total FROM daily WHERE day>=date('now','-29 days') ORDER BY day DESC").all()
  const sum=name=>results.reduce((s,r)=>s+(r.event===name?r.total:0),0)
  const ok=sum('compile_ok'),bad=sum('compile_error'),all=ok+bad
  const card=(name,v)=>'<article>'+name+'<strong>'+v+'</strong></article>'
  const chart=rows=>rows.map(([label,n])=>'<div><span>'+label+'</span><i style="width:'+100*n/Math.max(1,...rows.map(r=>r[1]))+'%"></i><b>'+n+'</b></div>').join('')
  const daily=Array.from({length:7},(_,i)=>{
    const d=new Date(Date.now()-i*86400000).toISOString().slice(0,10)
    return [d,results.filter(r=>r.day===d&&r.event.startsWith('compile_')).reduce((s,r)=>s+r.total,0)]
  })
  return html('<h1>Developer activity</h1><p>Last 30 UTC days · Counts include repeated actions. Automatic builds excluded.</p><section>'+
    card('Compiles',all)+card('Success rate',all?(ok*100/all).toFixed(1)+'%':'—')+
    card('Successful',ok)+card('Failed',bad)+card('ELF download clicks',sum('elf_download'))+
    card('Install copies',sum('install_copy'))+card('GitHub clicks',sum('github_click'))+
    card('Docs views',sum('docs_view'))+card('Docs → Playground',sum('docs_play'))+
    '</section><h2>Explicit compiles · 7 days</h2>'+chart(daily)+
    '<h2>Example selections</h2>'+chart(names.map((name,i)=>[name,sum(events[i+7])]).sort((a,b)=>b[1]-a[1]))+
    '<p>Docs → Playground counts link clicks. Browser privacy settings, automated traffic and repeated actions can affect totals.</p>')
}}
