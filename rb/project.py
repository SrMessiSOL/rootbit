"""Local, declaration-only, content-pinned packages. No build scripts or network."""
import hashlib
import json
import re
from pathlib import Path
from .language import check,ident
from .codec import MAX_SOURCE

MANIFEST='Rootbit.json'
LOCK='Rootbit.lock'

def read(path):
    check(path.is_file() and path.stat().st_size<=MAX_SOURCE,f'invalid or oversized file {path}')
    return path.read_bytes()

def create(folder):
    name = ident(folder.name.replace('-', '_'))
    folder.mkdir()
    (folder/'src').mkdir()
    (folder/MANIFEST).write_text(json.dumps(dict(name=name,version='0.1.0'),indent=2)+'\n')
    (folder/LOCK).write_text('{}\n')
    (folder/'src/main.root').write_text(f"""program {name}
input amount:u64
account state signer mut owned value:u64
require amount <= 1000000
prove amount * 2 <= 2000000
state.value = amount * 2
accept
""")
    (folder/'tests').mkdir()
    case = dict(inputs={'amount':21},accounts={'state':{'value':41}}, expect={'state.value':42})
    (folder/'tests/cases.json').write_text(json.dumps([case],indent=2)+'\n')
    (folder/'.gitignore').write_text('/build/\n')

def check_lock(base):
    """Check every lock entry, including dependencies not imported by main."""
    entries = lock(base)
    for name,digest in entries.items():
        data = read(local(base,'vendor/'+digest+'.root'))
        check(validate(data)==digest,'package integrity failure: '+name)
    return entries

def local(base,rel):
    p=base/rel
    check(p.resolve().is_relative_to(base.resolve()),'path outside project')
    return p

def lock(base):
    meta=json.loads(read(local(base,MANIFEST)))
    check(isinstance(meta,dict) and isinstance(meta.get('name'),str),'invalid project')
    deps=json.loads(read(local(base,LOCK)))
    check(isinstance(deps,dict) and len(deps)<=64,'invalid lock')
    for k,v in deps.items():
        ident(k)
        check(isinstance(v,str) and re.fullmatch('[a-f0-9]{64}',v),'invalid dependency hash')
    return deps

def validate(data):
    from .frontend import lower_errors
    from .features import functions
    for line in functions(lower_errors(data.decode())).splitlines():
        s=line.strip()
        check(not s or s.startswith(('#','native fn ','fn ','struct ','enum ','checked enum ','type ')),'libraries may contain declarations only')
    return hashlib.sha256(data).hexdigest()

def change(base,source=None,remove=None):
    deps=lock(base)
    if source:
        key=ident(source.stem)
        data=read(source)
        digest=validate(data)
        path=local(base,'vendor/'+digest+'.root')
        path.parent.mkdir(exist_ok=True)
        if not path.exists():
            with path.open('xb') as f:f.write(data)
        check(read(path)==data,'vendor hash mismatch')
        deps[key]=digest
    else:
        check(remove in deps,'unknown package')
        del deps[remove]
    check(len(deps)<=64,'too many packages')
    local(base,LOCK).write_text(json.dumps(deps,sort_keys=True,indent=2)+'\n')

def fragments(path, text):
    """One level of local source composition. No ambient search path."""
    if not re.search(r'(?m)^[ \t]*include\s+"', text):
        return text
    total = len(text.encode())
    result = []
    for line in text.splitlines():
        match = re.fullmatch(r'([ \t]*)include\s+"([a-zA-Z_]\w*\.inc)"\s*(?:#.*)?', line)
        if not match:
            check(not re.match(r'\s*include\s+"', line), "expected local .inc filename")
            result.append(line)
            continue
        data = read(local(path.resolve().parent, match[2]))
        total += len(data)
        check(total <= MAX_SOURCE, "combined source too large")
        block = data.decode()
        check(not re.search(r"(?m)^\s*(?:include|use|program)\b", block), "nested imports or program in fragment")
        result.extend(match[1] + row for row in block.splitlines())
    combined = "\n".join(result) + "\n"
    check(len(combined.encode()) <= MAX_SOURCE, "combined source too large")
    return combined


def source(path, *, text=None):
    if text is None: text=read(path).decode()
    text = fragments(path, text)
    if not re.search(r'(?m)^\s*use\s+',text):return text
    base=path.resolve().parent.parent
    deps=lock(base)
    output=[]
    namespaces={}
    old_names = set()
    total=len(text)
    for line in text.splitlines():
        m=re.fullmatch(r'\s*use\s+(\w+)(?:\s+as\s+(\w+))?\s*',line)
        if m:
            name=m[1]
            check(name in deps,'missing package '+name)
            data=read(local(base,'vendor/'+deps[name]+'.root'))
            check(validate(data)==deps[name],'package integrity failure')
            total+=len(data)
            check(total<=MAX_SOURCE,'project too large')
            line=data.decode()
            if m[2]:
                alias=ident(m[2])
                check(alias not in namespaces,'duplicate namespace '+alias)
                exports=set(re.findall(r'(?m)^\s*(?:native fn|fn|type|error|struct|(?:checked\s+)?enum)\s+(\w+)',line))
                prefix=alias+'__'
                check(prefix not in text,'reserved module prefix '+prefix)
                new_names = {prefix + export for export in exports}
                check(old_names.isdisjoint(new_names), 'module name collision')
                old_names.update(new_names)
                namespaces[alias]=exports
                def scope(token):
                    value=token[0]
                    if line[token.end():].lstrip().startswith(':'):
                        return value
                    return prefix+value if value in exports else value
                line=re.sub(r'"(?:[^"\\]|\\.)*"|#[^\n]*|\b\w+\b',scope,line)
        elif '::' in line:
            def resolve(token):
                if token[1] is None:return token[0]
                alias,member=token.groups()
                check(member in namespaces.get(alias,()),'unknown module member '+token[0])
                return alias+'__'+member
            line=re.sub(r'"(?:[^"\\]|\\.)*"|#.*|\b(\w+)::(\w+)\b',resolve,line)
        output.append(line)
    return '\n'.join(output)
