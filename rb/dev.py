"""Offline instruction test runner, templates and read-only devnet tooling."""
import argparse,base64,json,operator,pkgutil,struct,sys
from pathlib import Path
from . import ir, project, registry
from .compiler import Compiler
from .language import Program,check,SIZES
from .sbpf import LOAD, STORE, ALU, JUMPS

MASK=2**64-1
OPS=dict(zip(('+','-','*','/','%','&','|','^'),(operator.add,operator.sub,operator.mul,operator.floordiv,operator.mod,operator.and_,operator.or_,operator.xor)))
CMP=dict(zip(('==','!=','>','>=','<','<='),(operator.eq,operator.ne,operator.gt,operator.ge,operator.lt,operator.le)))
ARITH={ALU[k]:v for k,v in OPS.items()}
ARITH.update({0x67:operator.lshift,0x77:operator.rshift})
BRANCH={JUMPS[k]:v for k,v in CMP.items()}
READ={v:k for k,v in LOAD.items()}
WRITE={v:k for k,v in STORE.items()}

def fields(buf,start,layout,data):
    check(set(data)==set(layout),'missing or extra fields')
    for name,(offset,kind) in layout.items():
        size=SIZES[kind]
        x=data[name]
        check(type(x)==int and 0<=x<1<<(8*size),'field out of range')
        buf[start+offset:start+offset+size]=x.to_bytes(size,'little')

def simulate(c,binary,case,step=False,trace_limit=100000):
    p=c.p
    check(not p.pdas and not any(w[0]=='invoke' for _,w in p.body),'use LiteSVM for syscalls')
    buf=bytearray(len(p.accounts).to_bytes(8,'little'))
    positions={}
    for i,(k,a) in enumerate(p.accounts.items()):
        check(a.flags<={'mut','owned','signer'} and (a.size is not None or not a.fields),'expected fixed data accounts')
        size=a.size or 0
        pos=len(buf)
        positions[k]=pos
        buf.extend(bytes(10336+8*((size+7)//8)))
        buf[pos:pos+3]=bytes([255,int('signer' in a.flags and k not in case.get('unsigned',[])),int('mut' in a.flags)])
        buf[pos+8:pos+40]=(i+1).to_bytes(32,'little')
        buf[pos+80:pos+88]=size.to_bytes(8,'little')
        if a.fields:
            fields(buf,pos,a.fields,case['accounts'][k])
    buf.extend(p.input_size.to_bytes(8,'little'))
    pos=len(buf)
    buf.extend(bytes(p.input_size+32))
    fields(buf,pos,p.inputs,case.get('inputs',{}))
    buf.extend(bytes(4096))
    r=[0]*11
    r[10]=len(buf)
    code=list(struct.iter_unpack('<BBhi',binary[120:]))
    labels=dict((i,k) for k,i in c.sections)
    counts={}
    pc=0
    frames=[]
    trace=[]
    for _ in range(100000):
        check(0<=pc<len(code),'invalid pc')
        op,ds,off,imm=code[pc]
        d,s=ds&15,ds>>4
        label=labels[max(x for x in labels if x<=pc)]
        counts[label]=counts.get(label,0)+1
        if step and len(trace)<trace_limit:trace.append(dict(pc=pc,section=label,registers=r.copy(),instruction=c.insns[pc][-1]))
        pc+=1
        if op==0xbc:
            check(d==s and d<10 and off==imm==0,'invalid self MOV32')
            r[d]&=0xffffffff
            continue
        rhs=r[s] if op&8 else imm&MASK
        kind=op&~8
        if op==0x85 and s==1:
            frames.append((pc,r[6:10]))
            pc+=imm
            continue
        if op==0x95:
            if not frames:break
            pc,r[6:10]=frames.pop()
            continue
        if op==0xbf:r[d]=r[s]
        elif op==0xb7:r[d]=imm&MASK
        elif op==0x18:
            r[d]=(imm&0xffffffff)|((code[pc][3]&0xffffffff)<<32)
            pc+=1
        elif op==5:pc+=off
        elif op in READ or op in WRITE or op in (0x72,0x7a):
            width=READ.get(op,WRITE.get(op,1 if op==0x72 else 8))
            at=r[s if op in READ else d]+off
            check(0<=at<=len(buf)-width,'out of bounds')
            if op in READ:r[d]=int.from_bytes(buf[at:at+width],'little')
            else:buf[at:at+width]=((r[s] if op in WRITE else imm)&MASK).to_bytes(8,'little')[:width]
        elif kind in ARITH:r[d]=ARITH[kind](r[d],rhs)&MASK
        elif kind in BRANCH:
            if BRANCH[kind](r[d],rhs):pc+=off
        else:raise ValueError('unsupported opcode '+hex(op))
    else:raise ValueError('step limit')
    expected=case.get('status',0)
    check(type(expected)==int,'status must be an integer')
    check(r[0]==expected,f"expected {expected}, got {r[0]}")
    actual={}
    for k,a in p.accounts.items():
        for field,(off,typ) in a.fields.items():
            start=positions[k]+off
            actual[k+'.'+field]=case['accounts'][k][field] if r[0] else int.from_bytes(buf[start:start+SIZES[typ]],'little')
    for k,v in case.get('expect',{}).items():
        check(k in actual, 'unknown expected field '+k)
        check(actual[k]==v,f'wrong state {k}, expected {v}, got {actual[k]}')
    total=sum(counts.values())
    check(total<=case.get('max_local_cu',100000),'CU budget exceeded')
    return dict(status=r[0],state=actual,local_cu=total,by_section=counts,steps=trace)

def packages(restore,base):
    root=Path.cwd()
    deps=project.lock(root)
    for name,h in deps.items():
        path=project.local(root,'vendor/'+h+'.root')
        if not path.exists() and restore:
            data=registry.fetch(base,name+'.root' if base=='builtin' else h+'.root')
            check(project.validate(data)==h,'digest mismatch')
            path.parent.mkdir(exist_ok=True)
            with path.open('xb') as f:f.write(data)
        check(project.validate(project.read(path))==h,'invalid vendor file')
    print(json.dumps(deps))

DEFAULT_RPC_URL = "https://api.devnet.solana.com"
DEFAULT_TX_BYTES = 1232
MAX_SIMULATION_BYTES = 12288


def rpc_endpoint(url):
    from urllib.parse import urlsplit
    check(url and url.isascii() and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
          and "\\" not in url and "#" not in url, "invalid rpc url")
    try:
        endpoint = urlsplit(url)
        port = endpoint.port
        host = endpoint.hostname
    except ValueError:
        raise ValueError("invalid rpc url") from None
    check(endpoint.scheme in ("http", "https") and host and endpoint.username is None
          and not endpoint.netloc.endswith(":") and port != 0 and "%" not in host,
          "invalid rpc url")
    return url


def devnet(tx, rpc=DEFAULT_RPC_URL, max_tx_size=DEFAULT_TX_BYTES):
    from urllib.request import Request,urlopen
    endpoint = rpc_endpoint(rpc)
    check(type(max_tx_size) is int and 1 <= max_tx_size <= MAX_SIMULATION_BYTES,
          "invalid max transaction size")
    body=dict(jsonrpc='2.0',id=1,method='getVersion',params=[])
    if tx is not None:
        raw=base64.b64decode(project.read(tx).strip(),validate=True)
        check(0<len(raw)<=max_tx_size,'invalid transaction size')
        body.update(method='simulateTransaction',params=[base64.b64encode(raw).decode(),
                    dict(encoding='base64',sigVerify=False,replaceRecentBlockhash=True)])
    req=Request(endpoint,json.dumps(body).encode(),{'Content-Type':'application/json'})
    with urlopen(req,timeout=15) as f:result=json.load(f)
    check('result' in result,str(result))
    print(json.dumps(result['result'],indent=2))
    if tx:check(result['result']['value']['err'] is None,'simulation failed')

def template(name, folder):
    # project.create makes a new directory and seeds the example for "new".
    # Keep template data here so both the wheel and zipapp remain standalone.
    src = pkgutil.get_data('rb', 'templates/' + name + '.root')
    project.create(folder)
    (folder / 'src/main.root').write_bytes(src)
    path = folder / 'tests/cases.json'
    if name == 'counter':
        # Keep the contract separate from executable source. Building and
        # testing stay dependency-free. Certifying the exact ELF uses Z3.
        (folder / 'counter.promise').write_text("""source src/main.root
input amount:u64
account state signer mut owned value:u64
allow amount > 0 and state.value + amount <= 18446744073709551615
set state.value = state.value + amount
""", encoding='utf-8')
        cases = [
            dict(name=label, inputs=dict(amount=amount), accounts=dict(state=dict(value=before)),
                 unsigned=unsigned, status=status, expect={'state.value': after})
            for label, before, amount, unsigned, status, after in (
                ('increment', 41, 1, [], 0, 42),
                ('zero amount', 41, 0, [], 13, 41),
                ('missing signature', 41, 1, ['state'], 3, 41),
                ('overflow', MASK, 1, [], 11, MASK),
            )
        ]
    elif name == 'transfer':
        cases = [
            dict(inputs=dict(amount=amount), accounts=dict(source=dict(balance=9), destination=dict(balance=dest)),
                 unsigned=unsigned, status=status, expect={'source.balance': left, 'destination.balance': right})
            for dest, amount, unsigned, status, left, right in (
                (2, 4, [], 0, 5, 6),
                (2, 10, [], 13, 9, 2),
                (MASK, 1, [], 13, 9, MASK),
                (2, 4, ['source'], 3, 9, 2),
            )
        ]
    else:
        path.unlink()
        from .vm_examples import example
        fixture = path.with_name("litesvm.json")
        fixture.write_text(json.dumps(example(name), indent=2) + "\n", encoding="utf-8")
        path.with_name("README.md").write_text(f"""# Test {name} in LiteSVM

Install solders 0.29.0 in the same Python environment as Rootbit. The Developer
Preview ships tools/security/litesvm.lock with pinned hashes. From this folder
run `rootbit test` or `rootbit test --vm litesvm`. Edit tests/litesvm.json to
change the starting balances, transactions and expected account bytes.

The CLI compiles src/main.root with the experimental profile and loads that
ELF in a fresh in-memory bank. Fixture signers are public disposable keys.
Never fund them. No external RPC or deployment is involved.
""", encoding='utf-8')
        print(f'Created {folder}. Run rootbit test with LiteSVM. See tests/README.md')
        return
    path.write_text(json.dumps(cases, indent=2) + '\n', encoding='utf-8')
    print(f'Created {folder}. Run rootbit test from the project directory.')


def project_suite():
    root = Path.cwd()
    check((root / project.MANIFEST).is_file(),
          'Run rootbit test from the directory containing Rootbit.json or provide SOURCE CASES.')
    project.check_lock(root)
    source = project.local(root, 'src/main.root')
    cases = project.local(root, 'tests/cases.json')
    check(source.is_file(), 'Missing src/main.root in this project.')
    if not cases.is_file() and project.local(root, 'tests/README.md').is_file():
        raise ValueError('This project requires LiteSVM. Follow tests/README.md.')
    check(cases.is_file(), 'Missing tests/cases.json in this project.')
    return source, cases


def project_case(c, binary, case, number):
    """Show a case only after checking its expected status and state."""
    try:
        check(isinstance(case, dict), 'expected a JSON object')
        result = simulate(c, binary, case)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        label = case.get("name") if isinstance(case, dict) else None
        detail = f" ({label!r})" if label else ""
        raise ValueError(f"tests/cases.json case {number} failed{detail}: {exc}\n"
                         f"Replay: rootbit test --through {number}") from exc
    label = case.get('name') or f'case {number}'
    status = result['status']
    outcome = f'rejected (status {status})' if status else 'accepted'
    inputs = ', '.join(f'{key}={value}' for key, value in case.get('inputs', {}).items())
    changes = []
    for key, value in result['state'].items():
        account, field = key.split('.', 1)
        before = case['accounts'][account][field]
        changes.append(f'{key} {before} -> {value}')
    print(' | '.join(x for x in (f'PASS {label}', outcome, inputs, ', '.join(changes)) if x))


def run(argv):
    parser=argparse.ArgumentParser(prog='rootbit')
    sub=parser.add_subparsers(dest='cmd',required=True)
    for name in ('test','debug'):
        p=sub.add_parser(name)
        if name=='test':
            p.add_argument('source',type=Path,nargs='?',help='omit both paths for a project summary')
            p.add_argument('cases',type=Path,nargs='?',help='provide both paths for JSON lines')
            p.add_argument('--through', type=int, metavar='N',
                           help='run project cases 1 through N in order, including any setup transactions')
            p.add_argument('--vm', choices=['litesvm'], help='run the current project tests/litesvm.json')
            p.add_argument('--profile',choices=['experimental'],
                           help='use the shared build profile (automatic in project mode)')
        if name=='debug':
            p.add_argument('source',type=Path)
            p.add_argument('cases',type=Path)
            p.add_argument('--line',type=int)
            p.add_argument('--case',type=int)
            p.add_argument('--compact-errors',action='store_true')
    p=sub.add_parser('trace')
    p.add_argument('source',type=Path)
    p.add_argument('elf',type=Path)
    p.add_argument('registers',type=Path)
    p.add_argument('--line',type=int)
    p=sub.add_parser('template')
    p.add_argument('name',choices='counter transfer swap stake repay fill vault escrow'.split())
    p.add_argument('folder',type=Path)
    p=sub.add_parser('devnet')
    p.add_argument('--simulate',type=Path)
    p.add_argument('--rpc',default=DEFAULT_RPC_URL,help='HTTP(S) RPC endpoint for this request')
    p.add_argument('--max-tx-size',type=int,default=DEFAULT_TX_BYTES,
                   help='local decoded simulation limit in bytes (1-12288, default 1232)')
    for name in ('restore','audit-deps'):sub.add_parser(name).add_argument('--registry',default='builtin')
    a=parser.parse_args(argv)
    if a.cmd=='devnet':return devnet(a.simulate,rpc=a.rpc,max_tx_size=a.max_tx_size)
    if a.cmd=='template':return template(a.name, a.folder)
    if a.cmd in ('restore','audit-deps'):return packages(a.cmd=='restore',a.registry)
    if a.cmd=='trace':
        c=Compiler(Program(ir.encode(project.source(a.source))))
        binary,_=c.build()
        check(a.elf.read_bytes()==binary,'trace requires matching original ELF')
        data=a.registers.read_bytes()
        check(len(data)>0 and len(data)%96==0,'invalid LiteSVM register trace')
        labels={pc:name for name,pc in c.sections}
        counts={}
        for index,row in enumerate(struct.iter_unpack('<12Q',data)):
            pc=row[-1]
            check(pc<len(c.insns) and c.insns[pc][0]!=0,'invalid instruction offset')
            label=labels[max(k for k in labels if k<=pc)]
            counts[label]=counts.get(label,0)+1
            if a.line is not None and label.startswith(f'line {a.line} '):
                print(json.dumps(dict(step=index,pc=pc,registers=row[:-1],instruction=c.insns[pc][-1])))
        print(json.dumps(dict(local_cu=sum(counts.values()),by_section=counts)))
        return
    summary = a.cmd == 'test' and a.source is None
    if a.cmd == 'test' and a.through is not None and not summary:
        parser.error('--through requires project mode without positional paths')
    if a.cmd == 'test' and a.vm and not summary:
        parser.error('--vm litesvm requires a project directory without positional paths')
    if summary and (a.vm or (Path('tests/litesvm.json').is_file() and not Path('tests/cases.json').exists())):
        from .vm_test import run as vm_run
        return vm_run(through=a.through)
    if summary:
        a.source, a.cases = project_suite()
        a.profile = 'experimental'
    elif a.cases is None:
        parser.error('provide both SOURCE and CASES, or omit both to test the current project')
    cases=json.loads(project.read(a.cases))
    check(isinstance(cases,list) and cases,'empty test suite')
    if summary and a.through is not None:
        check(1 <= a.through <= len(cases), f'--through must be between 1 and {len(cases)}')
        print(f'Partial run | cases 1 through {a.through} of {len(cases)}')
        cases = cases[:a.through]
    if getattr(a, 'profile', None):
        from .build_profile import prepare
        _, c = prepare(project.source(a.source), {}, a.profile)
    else:
        c=Compiler(Program(ir.encode(project.source(a.source))))
    c.compact_errors=getattr(a,'compact_errors',False)
    binary,_=c.build()
    if summary:
        print(f'Offline simulation | profile {a.profile} | src/main.root')
        for number, case in enumerate(cases, 1):
            project_case(c, binary, case, number)
        print(f"{len(cases)} {'case' if len(cases)==1 else 'cases'} passed")
        return
    index=getattr(a,'case',None)
    check(index is None or 0<=index<len(cases),'case out of range')
    for i,case in enumerate(cases):
        if index is not None and i!=index:continue
        result=simulate(c,binary,case,a.cmd=='debug')
        if a.cmd=='debug' and a.line is not None:
            result['steps']=[s for s in result['steps'] if s['section'].startswith(f'line {a.line} ')]
        print(json.dumps(dict(case=i,**result)))
