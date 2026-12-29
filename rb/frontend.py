"""Rootbit 0.8 static layouts, bounded repetition and standard operations."""
import ast
import re
from .language import check,ident,SPL,SPL22
from .codec import MAX_SOURCE

NAME=r'[A-Za-z_]\w*'
SYSTEM='1'*32

def unroll(lines, native_loops=False):
    budget=16384
    def block(start,depth,inside_native=False):
        nonlocal budget
        check(depth<=8,"loop nesting exceeds 8")
        out=[]
        i=start
        while i<len(lines):
            line=lines[i]
            i+=1
            if line=='done':
                check(depth,'unexpected done')
                return out,i
            if line.startswith("while "):
                check(native_loops and re.fullmatch(r"while __rbi_guard[0-9]+ in 0[.][.][0-9]+", line),
                      "while requires checked integers and an explicit bound")
                body,i=block(i,depth+1,True)
                out.extend([line, *body, "done"])
                continue
            m=re.fullmatch(r'for (\w+) in 0\.\.(\d+)',line)
            dynamic=re.fullmatch(r'for (\w+) in 0\.\.(?:\w+(?:\.\w+)?|len\(\w+(?:\.\w+)?\))(?: limit \d+)?',line)
            if not m and dynamic:
                ident(dynamic[1])
                body,i=block(i,depth+1,True)
                out.extend([line,*body,'done'])
                continue
            if not m:
                out.append(line)
                continue
            name,n=m.groups()
            ident(name)
            check(1<=int(n)<=65535,'loop count must be 1..65535')
            native = native_loops or inside_native or int(n)>64
            body,i=block(i,depth+1,native)
            if native:
                check(not any(row.startswith(('fn ','account ','input ','struct ','enum ','pda ','callee ')) for row in body),
                      'loop bodies contain statements only')
                out.extend([f'for {name} in 0..{int(n)}', *body, 'done'])
                continue
            budget-=len(body)*int(n)
            check(budget>=0 and sum(map(len,body))*int(n)<=MAX_SOURCE,'loop expansion too large')
            for j in range(int(n)):
                for row in body:
                    check('"' not in row and not row.startswith(('fn ','account ','input ','struct ','enum ')),'loop bodies contain statements only')
                    out.append(re.sub(r'\b'+name+r'\b',str(j),row))
        check(not depth,'missing done')
        return out,i
    return block(0,0)[0]

def lower_errors(text):
    """Resolve source-only names before loops, layout expansion and IR encoding."""
    names, codes = {}, {}
    declarations = {'type','program','input','account','callee','pda','fn','struct','enum','checked','invariant','ensures'}
    body = False
    rows = text.splitlines()
    for i, row in enumerate(rows):
        # Mask literals so comments and text inside quotes cannot define an error.
        line = re.sub(r'"(?:[^"\\]|\\.)*"|#.*',
                      lambda m: '' if m[0].startswith('#') else '"' * len(m[0]), row)
        words = line.split()
        if not words:
            continue
        where = f'line {i+1}: '
        if words[0]=='error' and words[1:2]!=['=']:
            check(not body, where+'declare errors before statements')
            match = re.fullmatch(r'\s*error\s+([a-zA-Z_][a-zA-Z_0-9]{0,254})\s*=\s*([0-9]{1,10})\s*',line)
            check(match, where+'expected error Name = decimal_code')
            name, literal = match.groups()
            try:
                ident(name)
            except ValueError as exc:
                raise ValueError(where+str(exc)) from exc
            code = int(literal)
            check(16<=code<=0x7fffffff,where+'error code must be 16..2147483647')
            check(name not in names,where+'duplicate error '+name)
            check(code not in codes,where+f'error code {code} already names '+codes.get(code,''))
            names[name], codes[code] = code, name
            rows[i]=''
            continue
        if words[0] not in declarations:
            body = True
        if words[0]=='require':
            suffix = re.search(r'\belse\s+([a-zA-Z_]\w*)\s*$',line)
            if suffix:
                name = suffix[1]
                check(name in names, where+'unknown error '+name)
                rows[i] = row[:suffix.start(1)]+str(names[name])+row[suffix.end(1):]
    return '\n'.join(rows)


def lower(text,metadata=None,*,native_loops=False,typed_spans=False):
    if "solana." in text:
        check(len(text)<=MAX_SOURCE,"source too large")
        from .solana import expand as library
        text=library(text)
    check(len(text)<=MAX_SOURCE,'source too large')
    from .features import Guards,functions,PREFIX
    check(PREFIX not in text,'reserved compiler prefix '+PREFIX)
    if re.search(r'(?m)^\s*(?:match\s|struct\s)',text):
        from .layouts import expand
        text=expand(text)
    # Reserve flattened backing names for length-checked arrays. Capture
    # source identifiers before any generated indices or helper temporaries.
    source_ids=set(re.findall(r'\b[A-Za-z_]\w*\b',re.sub(r'"(?:[^"\\]|\\.)*"|#.*','',text)))
    guards=Guards()
    from .collections import Collections
    collections=Collections(guards,typed_spans,native_loops)
    if metadata is not None:
        metadata.clear()
        metadata['errors']={k:int(v) for k,v in re.findall(r'(?m)^\s*error\s+(\w+)\s*=\s*(\d+)',text)}
    if re.search(r'(?m)^\s*error\s+|^\s*require\b.*\belse\s+[A-Za-z_]',text):
        text=lower_errors(text)
    if re.search(r'(?m)^\s*fn\s+\w+(?:<\w+>|\s*\([^()]*\)\s*(?:#.*)?$)',text):
        text=functions(text)
    if not re.search(r'(?m)^\s*(?:type\s+|checked\s+enum\s+|(?:let|var)\s+\w+\s*:|enum |struct |for |done\b|init\(|create\(|transfer_checked\(|mint_to_checked\(|burn_checked\(|transfer_fee_checked\(|close\(|(?:input|account) .*\[)',text):
        return text
    # Preserve quoted literals while removing comments.
    lines=[re.sub(r'"(?:[^"\\]|\\.)*"|#.*',lambda m:'' if m[0].startswith('#') else m[0],s).strip() for s in text.splitlines()]
    structs,enums,fields,arrays,flags,callees={},{},{},{},{},{}
    output=[]
    if native_loops and not typed_spans:
        from .collections import compact_branches
        lines = compact_branches(lines)
    for line in unroll(lines,native_loops):
        if not line:continue
        words=line.split()
        if words[0]=='type':
            m=re.fullmatch(r'type\s+(\w+)\s*=\s*(u8|u64)\s+(\d+)\.\.(\d+)',line)
            check(m,'expected type Name = u64 min..max')
            name=ident(m[1])
            check(name not in ('u8','u64','u128','pubkey') and name not in guards.ranges
                  and name not in enums and name not in structs,'duplicate or reserved type '+name)
            lo,hi=int(m[3]),int(m[4])
            check(lo<=hi<1<<int(m[2][1:]),'invalid range for '+name)
            guards.ranges[name]=(m[2],lo,hi)
            continue
        checked=words[:2]==['checked','enum']
        if checked:words=words[1:]
        if words[0] in ('struct','enum'):
            check(len(words)>=3,'empty type')
            t=ident(words[1])
            check(t not in guards.ranges and t not in structs and t not in enums,'duplicate type')
            if words[0]=='struct':structs[t]=words[2:]
            else:
                vals=[ident(v) for v in words[2:]]
                check(len(vals)==len(set(vals)) and len(vals)<=256,'bad enum')
                enums[t]=vals
                if checked:guards.enums[t]=len(vals)
            continue
        if words[0]=='callee' and len(words)==3:callees[words[1]]=None if words[2]=='token_interface' else ast.literal_eval(words[2])
        if words[0] in ('account','input'):
            acc=words[0]=='account'
            check(len(words)>1,'empty declaration')
            obj=words[1] if acc else ''
            start=2 if acc else 1
            if words[-1].startswith(':'):
                check(words[-1][1:] in structs,'unknown struct')
                words=words[:-1]+structs[words[-1][1:]]
            plain=words[:start]
            names=[]
            for word in words[start:]:
                if ':' not in word:
                    plain.append(word)
                    continue
                m=re.fullmatch(r'(\w+):(\w+)(?:\[(?:(\w+)<=)?(\d+)\])?',word)
                check(m,'expected field:type or field:type[count]')
                name,kind,length,count=m.groups()
                declared=kind
                if kind in guards.ranges:
                    check(not count,'range types require scalar fields')
                    kind=guards.ranges[kind][0]
                if kind in enums:kind='u8'
                if count:
                    check(1<=int(count)<=1024,'array capacity must be 1..1024')
                    prefix=obj+'.' if obj else ''
                    collections.register(prefix+name,declared,int(count),prefix+length if length else None)
                    arrays[(obj+'.' if obj else '')+name]=int(count)
                for j in range(int(count or 1)):
                    key=name+(f'__{j}' if count else '')
                    if length:
                        check(key not in source_ids,'bounded backing fields require an indexed access')
                    qualified=(obj+'.' if obj else '')+key
                    guards.field(qualified,declared if declared in guards.enums or declared in guards.ranges else kind)
                    names.append(key)
                    plain.append(key+':'+kind)
            fields[obj]=names
            flags[obj]=set(words[start:])
            output.append(' '.join(plain))
            continue
        # Normalize whitespace in qualified names before checking a write.
        line=re.sub(r'"(?:[^"\\]|\\.)*"|\s*\.\s*',lambda m:m[0] if m[0].startswith('"') else '.',line)
        if guards.enums or guards.types:
            # An AST may discard parentheses around a store target.
            check(not re.match(r'\([^"=]*\)[^"=<>!]*=(?!=)',line),
                  'use a plain assignment target')
        guards.check_assignment(line,enums)
        def replace(m):
            if m[0].startswith('"'):return m[0]
            if m[1]:
                check(m[1] in arrays and int(m[2])<arrays[m[1]],'array index out of bounds')
                return m[1]+'__'+str(int(m[2]))
            if m[3] in enums:
                check(m[4] in enums[m[3]],'unknown enum variant')
                return str(enums[m[3]].index(m[4]))
            return m[0]
        def constants(row):
            return re.sub(r'"(?:[^"\\]|\\.)*"|\b(\w+(?:\.\w+)?)\[(\d+)\]|\b(\w+)\.(\w+)',replace,row)
        if collections.views or collections.keys or line.startswith(('for ','slice ')):
            parts=collections.lower(line)
            if parts!=[line]:
                for part in parts:
                    guards.expand(constants(part),arrays,output)
                continue
        line=constants(line)
        match=re.fullmatch(r'(create|init|transfer_checked|mint_to_checked|burn_checked|transfer_fee_checked)\((.*)\)',line)
        if not match:
            guards.expand(line,arrays,output)
            continue
        output.extend(guards.guards)
        guards.guards.clear()
        op,args=match.groups()
        vals=[a.strip() for a in args.split(',')]
        check(all(re.fullmatch(r'\w+(?:\.\w+)?',v) for v in vals),'use names or literals for standard operations')
        if op=='create':
            check(len(vals)==5,'create(payer, new, system, lamports, space)')
            p,n,sys,amount,size=vals
            check(callees.get(sys)==SYSTEM,'pin the System Program')
            output.extend([f'require {amount} > 0',f'require {size} <= 10240',f'require {n}.size == 0',f'require {n}.lamports == 0',
                f'invoke({sys}, [write_sign({p}), write_sign({n})], [u8(0),u8(0),u8(0),u8(0),u64({amount}),u64({size}),pubkey(program_id())])'])
        elif op in ('mint_to_checked','burn_checked'):
            check(len(vals)==6, 'expected program, mint, account, authority, amount, decimals')
            prog,mint,acct,auth,amount,dec=vals
            check(callees.get(prog)==SPL22, 'pin Token-2022')
            check('mint2022' in flags.get(mint,set()) and 'token2022' in flags.get(acct,set()),
                  'expected Token-2022 mint and account')
            burn=op=='burn_checked'
            first,second=(acct,mint) if burn else (mint,acct)
            output.extend([f'require {acct}.mint == {mint}.key', f'require {amount} > 0',
                           f'require {mint}.decimals == {dec}',
                           f'invoke({prog}, [write({first}),write({second}),sign({auth})], [u8({15 if burn else 14}),u64({amount}),u8({dec})])'])
        elif op=='init':
            obj=vals[0]
            layout=fields.get(obj,[])
            check(layout and layout[0]=='kind' and len(vals)==len(layout)+1,'init expects every field with kind first')
            check({'owned','mut'}<=flags[obj],'init requires mut owned')
            check('signer' in flags[obj],'init requires the state signature')
            output.extend([f'require {obj}.kind == 0',f'require {vals[1]} > 0'])
            output.extend(f'{obj}.{k} = {v}' for k,v in zip(layout,vals[1:]))
        else:
            fee=op=="transfer_fee_checked"
            check(len(vals)>=7+fee,'missing transfer arguments')
            prog,src,mint,dst,auth,amount,dec=vals[:7]
            target=callees.get(prog)
            check(target in (SPL,SPL22),'pin a supported token program')
            tag='token' if target==SPL else 'token2022'
            check(all(tag in flags.get(t,set()) for t in (src,dst)),'token program mismatch')
            extra=vals[7+fee:]
            if fee or extra:check(target==SPL22,'fee and hook accounts require Token-2022')
            accounts=[f'write({src})',f'read({mint})',f'write({dst})',f'sign({auth})']
            for meta in extra:
                check(meta in flags and meta not in callees,'declare each extra account')
                accounts.append(('write' if 'mut' in flags[meta] else 'read')+f'({meta})')
            data=f'u8(26),u8(1),u64({amount}),u8({dec}),u64({vals[7]})' if fee else f'u8(12),u64({amount}),u8({dec})'
            output.extend([f'require {src}.mint == {mint}.key',f'require {dst}.mint == {mint}.key',f'require {src}.authority == {auth}.key',f'require {amount} > 0',
                f'invoke({prog}, [{",".join(accounts)}], [{data}])' ])
    if metadata is not None:
        if guards.ranges:
            metadata['ranges']={k:dict(base=b,min=str(lo),max=str(hi)) for k,(b,lo,hi) in guards.ranges.items()}
            metadata['rangeFields']={k:v for k,v in guards.types.items() if v in guards.ranges and ('.' in k or k in fields.get('',[]))}
        if collections.lengths:metadata['arrayLengths']={base:k for k,base in collections.lengths.items()}
        metadata.update(enums=enums,checkedEnums=sorted(guards.enums),arrays=arrays,
                        enumFields={k:v for k,v in guards.types.items() if v in guards.enums and ('.' in k or k in fields.get('',[]))})
    return '\n'.join(output)
