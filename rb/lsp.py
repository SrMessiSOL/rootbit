"""Rootbit stdio language server. No filesystem reads for editor buffers."""
import json
import re
import sys
from difflib import get_close_matches
from . import build_profile
from .compiler import Compiler
from .ir import encode
from .language import Program, META, TOKEN_FIELDS

KEYWORDS = 'solana match case type fn muldiv muldiv_up muldiv_strict pow_scaled program error checked enum struct use as return input account callee pda require prove invariant ensures let var if else end invoke accept signer mut owned token token2022 mint2022 clockvar transfer_checked transfer_fee_checked'.split()

def completions(text, prefix):
    from .solana import FORMS, expand
    if re.search(r'\bsolana\.\w*$',prefix):return sorted(FORMS)
    if 'solana.' in text:
        try:text=expand(text)
        except ValueError:pass
    match = re.search(r'(\w+(?:\.\w+)*)\.\w*$', prefix)
    if match:
        parts = match[1].split('.')
        root = parts.pop(0)
        types, fields, members = {}, set(), {}
        for row in text.splitlines():
            words = row.split('#')[0].split()
            if words[:1]==['checked']:words=words[1:]
            if words[:2]==['enum',root]:return sorted(words[2:])
            if len(words)<2:continue
            if words[0]=='struct':
                name,_,param=words[1].rstrip('>').partition('<')
                types[name]=(param,words[2:])
            if words[:2]==['account',root]:
                fields.update(META)
                if {'token','token2022','token_any'} & set(words[2:]):fields.update(TOKEN_FIELDS)
                if 'clockvar' in words[2:]:fields.update(['slot','epoch','unix_timestamp'])
                if 'rentvar' in words[2:]:fields.add('per_byte')
                if {'mint2022','mint_any'} & set(words[2:]):fields.update(['supply','decimals'])
                members=dict(w.split(':',1) for w in words[2:] if ':' in w)
            if words[0]=='input':
                for w in words[1:]:
                    if w.startswith(root+':'):members['']=w.split(':',1)[1]
        for key in ['']+parts:
            if key:fields.clear()
            if key not in members:
                if key:return []
                continue
            name,_,arg=members[key].rstrip('>').partition('<')
            param,items=types.get(name,('',[]))
            members={}
            for item in items:
                field,_,kind=item.partition(':')
                members[field]=arg if kind==param else kind
        return sorted(fields | set(members))
    return sorted(set(KEYWORDS + re.findall(r'^\s*(?:account|callee|let|var|fn|error|struct|enum|checked enum|type)\s+(\w+)',text,re.M)
                      +re.findall(r'\b(\w+)\s*:',text)))


_FLAGS = {
    'signer': 'Require a transaction signature.',
    'mut': 'Require writable access.',
    'owned': 'Require ownership by this program.',
    'token': 'Check the classic SPL Token owner and layout.',
    'token2022': 'Check the Token-2022 owner and base layout.',
    'fresh': 'Create this writable PDA before storing data.',
    'clockvar': 'Read the Clock sysvar.',
    'rentvar': 'Read the Rent sysvar.',
}


def preview_items(text, prefix):
    """Guide edits in incomplete buffers. The compiler still validates each declaration."""
    from .semantics import INTS
    from .solana import FORMS
    code = re.sub(r'"(?:[^"\\]|\\.)*"', '""', prefix)
    if '#' in code or code.count('"') % 2:
        return []
    fragment = re.search(r'\w*$', code)[0]
    checked = bool(re.search(r'(?m)^\s*checked integers\s*(?:#.*)?$', text))
    if re.match(r'\s*(?:input|account)\s+.*\w:\w*$', code):
        types = (INTS if checked else {'u8', 'u64'}) | {'pubkey'}
        choices = {k: 'Solana public key' if k == 'pubkey' else
                   f"{k[1:]}-bit {'unsigned' if k[0]=='u' else 'signed'} integer" for k in types}
    elif re.match(r'\s*require\s+.*\belse\s+\w*$', code):
        choices = {k: f'Error {v}' for k, v in re.findall(r'(?m)^\s*error\s+(\w+)\s*=\s*(\d+)', text)}
    elif re.match(r'\s*account\s+\w+\s+(?:\w+\s+)*\w*$', code):
        flags = set(code[:len(code)-len(fragment)].split()[2:])
        layouts = [{'mut','owned','signer'}, {'mut','signer','token'}, {'mut','signer','token2022'},
                   {'clockvar'}, {'rentvar'}]
        if checked:
            layouts.append({'mut','fresh'})
        choices = {k: _FLAGS[k] for layout in layouts if flags <= layout for k in layout - flags}
    elif re.search(r'\bsolana\.\w*$', code):
        choices = {k: f"solana.{k}({', '.join(args)})" for k, (args, _) in FORMS.items()}
    else:
        choices = dict.fromkeys(completions(text, code), '')
        member = re.search(r'\b(\w+)\.\w*$', code)
        if member:
            obj = member[1]
            row = re.search(r'(?m)^\s*account\s+' + re.escape(obj) + r'\b([^#\n]*)', text)
            if row:
                fields = dict(re.findall(r'\b(\w+):([^\s]+)', row[1]))
                for name in choices:
                    kind = fields.get(name) or (META.get(name) or TOKEN_FIELDS.get(name) or (0, ''))[1]
                    choices[name] = f'{obj}.{name}' + (f' · {kind}' if kind else '')
    return [dict(label=k, detail=choices[k]) for k in sorted(choices) if k.startswith(fragment)]


def symbols(text):
    """Index top-level declarations and account fields in the current buffer."""
    for line,row in enumerate(text.split('\n')):
        code=row.split('#',1)[0]
        decl=re.match(r'\s*(?:(?:checked )?(?:account|callee|let|var|fn|enum|struct|error|type|program)\s+|solana\.(?:custody_state|token_program)\(\s*)(\w+)',code)
        base=''
        if decl:
            yield decl[1],line,decl.start(1),decl.end(1)
            if code.lstrip().startswith(('account ','struct ')):base=decl[1]+'.'
        if base or code.lstrip().startswith('input '):
            for field in re.finditer(r'\b(\w+)\s*:',code):
                yield base+field[1],line,field.start(1),field.end(1)


def locations(text,uri):
    for name,line,start,end in symbols(text):
        yield name,dict(uri=uri,range=dict(start=dict(line=line,character=start),
                                         end=dict(line=line,character=end)))


def definition(text,uri,pos):
    lines=text.split('\n')
    if not 0<=pos['line']<len(lines):return []
    line=lines[pos['line']].split('#',1)[0]
    col=len(line.encode('utf-16-le')[:pos['character']*2].decode('utf-16-le','ignore'))
    if col!=pos['character']:return []
    for m in re.finditer(r'\b\w+(?:\.\w+)*',line):
        if m.start()<=col<=m.end():
            key=m[0]
            if col<=m.start()+len(key.split('.')[0]):key=key.split('.')[0]
            entries=dict(locations(text,uri))
            return [entries[k] for k in (key,key.split('.')[0]) if k in entries][:1]
    return []


_HINTS = {
    'missing final accept': 'End the program with accept after the final guard or state update.',
    'missing done': 'Close the loop with done.',
    'missing end': 'Close the conditional with end.',
    'unknown error': 'Declare a named error before the statements, for example error InvalidAmount = 7002.',
    'unknown variable': 'Check the input and local names. Qualify a field with its account name.',
    'field assignment requires a writable': 'Check the target field and its account permissions. Only writable program-owned data can be assigned.',
    'cannot write immutable': 'Check the declaration. Inputs and let bindings cannot be reassigned. Account writes require writable data.',
    'unknown Solana library call': 'Use completion after solana. to inspect the supported calls and parameters.',
}


def explain(text, issue):
    """Add advice only to a real compiler error. Never infer a diagnostic from a completion."""
    message = issue['message']
    lines = text.split('\n')
    line = issue['range']['start']['line']
    hint = next((v for k, v in _HINTS.items() if k in message), '')
    if 'missing final accept' in message:
        line = max((i for i, s in enumerate(lines) if s.partition('#')[0].strip()), default=0)
    marker = re.search(r"\bunknown (?:field|value|integer|variable|account|error|function) '?(\w+(?:\.\w+)*)", message)
    row = lines[line].rstrip('\r')
    start, end = len(row) - len(row.lstrip()), len(row)
    if marker:
        name = marker[1]
        # Some lowered lines do not match the source. Recover only an unambiguous use.
        token = re.compile(r'\b' + re.escape(name) + r'\b')
        found = token.search(row.partition('#')[0])
        if not found:
            hits = [(i, match) for i, s in enumerate(lines) if (match := token.search(s.partition('#')[0]))]
            if len(hits) == 1:
                line, found = hits[0]
                row = lines[line].rstrip('\r')
        if found:
            start, end = found.span()
        obj, dot, field = name.rpartition('.')
        if dot and len(name) <= 255:
            fields = completions(text, obj + '.')
            close = get_close_matches(field, fields, n=1, cutoff=0.7)
            if close and field not in fields:
                hint = f'Did you mean {obj}.{close[0]}?'
            else:
                hint = f'Check the layout and request completion after {obj}.'
    if hint:
        issue['message'] += '\n' + hint
    def point(col):
        return dict(line=line, character=len(row[:col].encode('utf-16-le')) // 2)
    issue['range'] = dict(start=point(start), end=point(end))


def diagnostics(text, profile=None):
    try:
        if len(text)>65536: raise ValueError('editor source limit exceeded')
        if profile:
            _, compiler = build_profile.prepare(text, {}, profile)
            compiler.build()
        else:
            Compiler(Program(encode(text))).build()
        return []
    except Exception as exc:
        m=re.search(r'line (\d+)',str(exc))
        line=max(0,min(text.count('\n'),int(m[1])-1 if m else 0))
        point=dict(line=line,character=0)
        issue = dict(range=dict(start=point,end=point),severity=1,source='rootbit',message=str(exc))
        if profile and len(text)<=65536:
            explain(text, issue)
        return [issue]

def serve(inp=None,out=None):
    inp=inp or sys.stdin.buffer
    out=out or sys.stdout.buffer
    docs={}
    profile=None
    def send(**msg):
        body=json.dumps(dict(jsonrpc='2.0',**msg)).encode()
        out.write(f'Content-Length: {len(body)}\r\n\r\n'.encode()+body)
        out.flush()
    while True:
        length=None
        while True:
            h=inp.readline(8192)
            if not h: return
            if not h.strip():break
            if h.lower().startswith(b'content-length:'):length=int(h.split(b':',1)[1])
        if length is None or not 0<length<=2**22:return
        msg=json.loads(inp.read(length))
        method=msg.get('method')
        p=msg.get('params') or {}
        doc=p.get('textDocument',{})
        uri=doc.get('uri')
        result=None
        if method=='initialize':
            options = p.get('initializationOptions')
            profile = options.get('profile') if isinstance(options,dict) else None
            if profile not in (None, build_profile.NAME):
                send(id=msg['id'],error=dict(code=-32602,message='Unsupported Rootbit profile'))
                return
            triggers = ['.', ':'] if profile else ['.']
            result={'capabilities':{'textDocumentSync':1,'definitionProvider':True,'documentSymbolProvider':True,'completionProvider':{'triggerCharacters':triggers}}}
            if profile:
                result['capabilities']['experimental'] = dict(rootbitProfile=profile)
        elif method=='exit':return
        elif method in ('textDocument/didOpen','textDocument/didChange','textDocument/didClose'):
            if method.endswith('didClose'):
                docs.pop(uri,None)
                issues=[]
            else:
                docs[uri]=doc['text'] if 'text' in doc else p['contentChanges'][-1]['text']
                issues=diagnostics(docs[uri], profile)
            send(method='textDocument/publishDiagnostics',params=dict(uri=uri,version=doc.get('version'),diagnostics=issues))
        elif method=='textDocument/definition':
            result=definition(docs.get(uri,''),uri,p['position'])
        elif method=='textDocument/documentSymbol':
            result=[dict(name=k,kind=13,location=v) for k,v in locations(docs.get(uri,''),uri)]
        elif method=='textDocument/completion':
            text=docs.get(uri,'')
            pos=p['position']
            lines=text.split('\n')
            line=lines[pos['line']] if 0<=pos['line']<len(lines) else ''
            prefix=line.encode('utf-16-le')[:2*pos['character']].decode('utf-16-le','ignore')
            result=preview_items(text,prefix) if profile else [{'label':k} for k in completions(text,prefix)]
        elif method!='shutdown' and 'id' in msg:
            send(id=msg['id'],error=dict(code=-32601,message='Unsupported method'))
            continue
        if 'id' in msg:send(id=msg['id'],result=result)
