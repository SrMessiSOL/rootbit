"""Source-level extensions. All runtime checks become ordinary IR guards."""
import ast
import re
from .language import ident,check
from .codec import MAX_SOURCE, LEX

HEADER=re.compile(r'fn\s+(\w+)\s*\(([^()]*)\)\s*')
GENERIC=re.compile(r'fn\s+(\w+)<(\w+)>\s*\(([^()]*)\)\s*->\s*\2')
QUOTED=r'"(?:[^"\\]|\\.)*"'
DECL={'type','program','struct','enum','checked','input','account','callee','pda','fn','error','invariant','ensures'}
PREFIX='__rb24_'


def call_expression(expr, defs):
    """Associate generic widths with call sites without inventing identifiers."""
    widths = {}
    if '<' in expr:
        tokens = [m for m in LEX.finditer(expr) if not m[0].isspace()]
        masked = bytearray(expr.encode())
        # Python AST columns are UTF-8 byte offsets, even in a Unicode line.
        pos = byte_pos = 0
        for i in range(len(tokens)-4):
            name = tokens[i]
            if name[0] not in defs or (i and tokens[i-1][0] == '.'):
                continue
            opening, kind, closing, paren = tokens[i+1:i+5]
            if (opening[0], closing[0], paren[0]) != ('<', '>', '('):
                continue
            if expr[name.end():closing.end()] != '<'+kind[0]+'>' or not kind[0].isidentifier():
                continue
            byte_pos += len(expr[pos:name.start()].encode())
            pos = name.start()
            widths[byte_pos] = kind[0]
            start = byte_pos + len(name[0].encode())
            size = len(kind[0].encode()) + 2
            masked[start:start+size] = b' ' * size
        expr = masked.decode()
    return ast.parse(expr, mode='eval').body, widths


def functions(text):
    """Expand straight-line numeric functions. Evaluate arguments exactly once."""
    defs={}
    lines=iter(enumerate(text.splitlines(),1))
    output=[]
    serial=0
    length=0
    started=False
    for number,line in lines:
        row=line.partition('#')[0].strip()
        header=HEADER.fullmatch(row)
        generic=GENERIC.fullmatch(row)
        if header or generic:
            defaults=[]
            if generic:
                name,param,raw=generic.groups()
                ident(param)
                args=[]
                for arg in raw.split(','):
                    m=re.fullmatch(r'\s*(\w+)\s*:\s*(\w+)\s*',arg)
                    check(m and m[2]==param,'expected parameter of type '+param)
                    args.append(ident(m[1]))
            else:
                name=header[1]
                args=[]
                for item in header[2].split(',') if header[2].strip() else ():
                    param,eq,default=item.partition('=')
                    args.append(ident(param.strip()))
                    if eq:
                        literal=default.strip()
                        check(re.fullmatch(r'[0-9]{1,20}',literal) and int(literal)<2**64,
                              f'line {number}: {name}.{args[-1]} expects a u64 literal default')
                        defaults.append(ast.Constant(int(literal)))
                    else:
                        check(not defaults,f'line {number}: required parameter after default in {name}')
            check(not started,f'line {number}: declare functions before statements')
            ident(name)
            check(name not in {'muldiv','muldiv_up','muldiv_strict','pow_scaled'},'reserved arithmetic routine')
            check(name not in defs and len(args)==len(set(args)),f'line {number}: duplicate function or parameter')
            available=set(args)
            body=[]
            for n,raw in lines:
                part=raw.partition('#')[0].strip()
                if not part:continue
                if part=='end':break
                m=re.fullmatch(r'(?:let\s+(\w+)\s*=\s*|(require|return)\s+)(.+)',part)
                check(m and (not body or body[-1][0]!='return'),f'line {n}: expected let, require or final return')
                code=''
                expr=m[3]
                if m[2]=='require' and ' else ' in expr:
                    expr,error=expr.rsplit(' else ',1)
                    check(error.isdecimal() and 16<=int(error)<=2147483647,'invalid function error')
                    code=' else '+error
                try:
                    tree=ast.parse(expr.strip(),mode='eval').body
                except SyntaxError as exc:
                    raise ValueError(f'line {n}: invalid function expression') from exc
                for node in ast.walk(tree):
                    check(isinstance(node,(ast.Name,ast.Constant,ast.Load,ast.BinOp,ast.operator,ast.Compare,ast.cmpop)),
                          f'line {n}: expected scalar arithmetic')
                    if isinstance(node,ast.Name):
                        check(node.id in available,f'line {n}: unknown function variable {node.id}')
                if m[1]:
                    check(ident(m[1]) not in available,'duplicate function local')
                    available.add(m[1])
                body.append((m[2] or 'let',m[1],expr,code))
            else:
                raise ValueError(f'line {number}: missing function end')
            check(body and body[-1][0]=='return','function requires a final return')
            defs[name]=(args,body,bool(generic),defaults)
            continue
        if row and row.split()[0] not in DECL:started=True
        if not defs or not started or '(' not in row:
            output.append(line)
            continue
        statement=re.fullmatch(r'((?:require|if)\s+|.+?\s*(?<![=<>!])=(?!=)\s*)(.+)',row)
        if not statement:
            output.append(line)
            continue
        prefix,expr=statement.groups()
        expr,sep,error=expr.partition(' else ') if prefix.strip()=='require' else (expr,'','')
        try:
            tree, widths = call_expression(expr, defs)
        except SyntaxError:
            output.append(line)
            continue
        def named(node):
            return isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in defs
        if not any(map(named,ast.walk(tree))):
            output.append(line)
            continue
        check(not any(isinstance(t,(ast.BoolOp,ast.IfExp,ast.Lambda,ast.comprehension))
                      for t in ast.walk(tree)),f'line {number}: conditional function expansion unsupported')
        def emit(node,prefix=None,kind_arg=None):
            nonlocal serial,length
            name=node.func.id
            args,body,generic,defaults=defs[name]
            check((kind_arg in ('u8','u64')) if generic else kind_arg is None,
                  'generic function expects <u8> or <u64>' if generic else 'unexpected type argument')
            check(isinstance(node,ast.Call) and not node.keywords,f'line {number}: expected positional arguments for {name}')
            missing=len(args)-len(node.args)
            check(0<=missing<=len(defaults),
                  f'line {number}: wrong function arguments for {name}, expected {len(args)-len(defaults)}..{len(args)}, got {len(node.args)}')
            if missing:node.args.extend(defaults[-missing:])
            serial+=1
            names={}
            def local(name):
                return PREFIX+str(serial)+'_'+name
            for param,actual in zip(args,node.args):
                names[param]=local(param)
                output.append(f'let {names[param]} = '+ast.unparse(actual))
                if kind_arg=='u8':
                    output.append(f'require {names[param]} <= 255')
            for kind,key,expr,code in body:
                value=re.sub(r'\b[A-Za-z_]\w*\b',lambda m:names[m[0]],expr)
                if kind=='let':
                    names[key]=local(key)
                    output.append(f'let {names[key]} = {value}')
                elif kind=='require':
                    output.append('require '+value+code)
                else:
                    if kind_arg=='u8':
                        result=PREFIX+str(serial)+'result'
                        output.extend([f'let {result} = {value}',f'require {result} <= 255'])
                        value=result
                    result=PREFIX+str(serial)+'ret'
                    output.append((prefix or 'let '+result+' = ')+value)
                length+=len(output[-1])
                check(length<=MAX_SOURCE and len(output)<=16384,'function expansion too large')
            return ast.Name(id=result,ctx=ast.Load())
        from .evaluation import OrderedCalls
        def bind(value):
            nonlocal serial, length
            serial += 1
            key = PREFIX + str(serial) + 'operand'
            output.append(f'let {key} = ' + ast.unparse(value))
            length += len(output[-1])
            check(length <= MAX_SOURCE and len(output) <= 16384, 'function expansion too large')
            return ast.Name(id=key, ctx=ast.Load())

        direct = named(tree) and prefix.strip().endswith('=')
        def expand(node):
            if not named(node):
                return node
            return emit(node, prefix if direct and node is tree else None,
                        widths.get(node.func.col_offset))
        lowered = OrderedCalls(tree, named, expand, bind).visit(tree)
        if not direct:output.append(prefix+ast.unparse(lowered)+sep+error)
    return '\n'.join(output)


class Guards:
    def __init__(self):
        self.enums={}
        self.ranges={}
        self.types={}
        self.serial=0
        self.guards=[]
        self.count=0

    def temp(self):
        self.serial+=1
        return PREFIX+'tmp'+str(self.serial)

    def range_checks(self,name,kind):
        _,lo,hi=self.ranges[kind]
        return [f'require {name} >= {lo}', f'require {name} <= {hi}']

    def field(self,name,kind):
        if kind in self.ranges:
            self.guards.extend(self.range_checks(name,kind))
        self.types[name]=kind
        if kind in self.enums:
            self.guards.append(f'require {name} < {self.enums[kind]}')

    def check_assignment(self,line,enums):
        # Check direct typed transfers before names are replaced by tags.
        target=re.fullmatch(r'(?:(?:var|let)\s+)?(\w+(?:\.\w+)?)(?:\[\w+\])?\s*(?::\s*(\w+))?\s*=(?!=)\s*(.+)',line)
        if not target:return
        lhs,declared,expr=target.groups()
        kind=declared or self.types.get(lhs) or self.types.get(lhs+'__0')
        if kind in self.ranges:
            # A named domain accepts existing values of the same domain,
            # literals, or a whole RHS explicit conversion checked below.
            if expr.isdecimal():
                _,lo,hi=self.ranges[kind]
                check(lo<=int(expr)<=hi,f'{lhs} expects {kind} in {lo}..{hi}')
            else:
                if self.types.get(expr)!=kind:
                    try:
                        call=ast.parse(expr,mode='eval').body
                    except SyntaxError:
                        call=None
                    check(isinstance(call,ast.Call) and isinstance(call.func,ast.Name)
                          and call.func.id==kind and len(call.args)==1 and not call.keywords
                          and expr.startswith(kind+'('),
                          f'{lhs} expects {kind}, use {kind}(value) for a checked conversion')
            return
        if kind not in self.enums:return
        src=re.sub(r'\[\w+\]$','__0',expr)
        source=self.types.get(src)
        if re.fullmatch(r'\w+\.\w+',expr) and expr.split('.')[0] in enums:
            source=expr.split('.')[0]
        check(source not in enums or source==kind,f'cannot assign {source} to {kind}')
        if expr.isdecimal():
            check(int(expr)<self.enums[kind],f'invalid {kind} discriminant')

    def expand(self,line,arrays,output):
        if line.split()[0] in DECL:
            output.append(line)
            return
        output.extend(self.guards)
        self.guards.clear()
        index=r'(\w+(?:\.\w+)?)\[([A-Za-z_]\w*(?:\.\w+)?)\]'
        def access(base,idx):
            check(base in arrays,'unknown array '+base)
            size=arrays[base]
            self.count+=size
            check(self.count<=4096,'dynamic array expansion too large')
            check(self.types[base+'__0']!='pubkey','dynamic pubkey indexing is unsupported')
            pos=self.temp()
            output.extend([f'let {pos} = {idx}',f'require {pos} < {size}'])
            return pos,size

        def read(m):
            if m[0].startswith('"'):return m[0]
            base=m[1]
            pos,size=access(base,m[2])
            value=self.temp()
            output.append(f'var {value} = {base}__0')
            for i in range(1,size):
                output.extend([f'if {pos} == {i}',f'{value} = {base}__{i}','end'])
            return value

        store=re.fullmatch(index+r'\s*=(?!=)\s*(.+)',line)
        if store:
            base,idx,expr=store.groups()
            check('.' in base,'cannot write input array')
            pos,size=access(base,idx)
            expr=re.sub(QUOTED+'|'+index,read,expr)
            value=self.temp()
            output.append(f'let {value} = {expr}')
            kind=self.types[base+'__0']
            if kind in self.enums:
                output.append(f'require {value} < {self.enums[kind]}')
            for i in range(size):
                output.extend([f'if {pos} == {i}',f'{base}__{i} = {value}','end'])
            return
        line=re.sub(QUOTED+'|'+index,read,line)
        decl=re.fullmatch(r'(let|var)\s+(\w+)\s*:\s*(\w+)\s*=\s*(.+)',line)
        if decl and decl[3]!='u128':
            head,name,kind,value=decl.groups()
            if kind in self.ranges:
                self.types[name]=kind
                if value.startswith(kind+'('):value=value[len(kind):]
                output.append(f'{head} {name} = {value}')
                output.extend(self.range_checks(name,kind))
                return
            check(kind in ('u8','u64') or kind in self.enums,'unknown local type '+kind)
            self.types[name]=kind
            output.append(f'{head} {name} = {value}')
            if kind!='u64':
                output.append(f'require {name} < {self.enums.get(kind,256)}')
            return
        assign=re.fullmatch(r'(\w+(?:\.\w+)?)\s*=(?!=)\s*(.+)',line)
        if assign:
            kind=self.types.get(assign[1])
            if kind in self.ranges:
                tmp=self.temp()
                value=assign[2]
                if value.startswith(kind+'('):value=value[len(kind):]
                output.append(f'let {tmp} = {value}')
                output.extend(self.range_checks(tmp,kind))
                output.append(f'{assign[1]} = {tmp}')
                return
            if kind in self.enums or kind=='u8' and '.' not in assign[1]:
                tmp=self.temp()
                output.extend([f'let {tmp} = {assign[2]}',
                               f'require {tmp} < {self.enums.get(kind,256)}',f'{assign[1]} = {tmp}'])
                return
        output.append(line)
