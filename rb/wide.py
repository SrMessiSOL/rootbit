"""Lower packed u128 fields and expressions to checked Rootbit scalar IR."""
import ast
import re
from .language import check, ident
from .codec import MAX_SOURCE

B = 1 << 32
M = (1 << 64) - 1


def lower(source):
    if not re.search(r':\s*u128\b|=\s*narrow\(', source):
        return source
    check('__rb17' not in source, 'reserved wide integer prefix')
    wide, output = {}, []
    serial = 0

    def fresh():
        nonlocal serial
        serial += 1
        check(serial <= 2048, 'wide expansion limit')
        return '__rb17t' + str(serial)

    def bind(expr, mutable=False):
        name = fresh()
        output.append(('var ' if mutable else 'let ') + name + ' = ' + expr)
        return name

    def pair(name):
        return name+'__rb17lo',name+'__rb17hi'

    def compute(n):
        if isinstance(n,ast.Constant):
            check(type(n.value) is int and 0<=n.value<1<<128, 'u128 literal out of range')
            return str(n.value & M),str(n.value >> 64)
        if isinstance(n,(ast.Name,ast.Attribute)):
            key=ast.unparse(n)
            return wide.get(key,(key,'0'))
        check(isinstance(n,ast.BinOp),'expected a wide arithmetic expression')
        a,h=compute(n.left)
        b,k=compute(n.right)
        return limb_op(n.op,(a,h),(b,k),bind,output)

    def ratio(node):
        # Only fuse scalar leaves. Compound operands may require wide
        # intermediates before the product, so keep their original lowering.
        if not (isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div)
                and isinstance(node.left,ast.BinOp) and isinstance(node.left.op,ast.Mult)):
            return None
        args=[node.left.left,node.left.right,node.right]
        for arg in args:
            if isinstance(arg,ast.Constant) and type(arg.value) is int and 0<=arg.value<=M:continue
            if not isinstance(arg,(ast.Name,ast.Attribute)) or ast.unparse(arg) in wide:return None
        return 'muldiv('+','.join(map(ast.unparse,args))+')'

    shadowed=re.search(r'(?m)^\s*fn\s+muldiv\b',source)
    budget=0
    for raw in source.splitlines():
        line=raw.split('#',1)[0].strip()
        if not line:continue
        words=line.split()
        if words[0] in ('account','input'):
            prefix=words[1]+'.' if words[0]=='account' else ''
            def field(m):
                name=ident(m[1])
                key=prefix+name
                check(key not in wide,'duplicate wide field')
                wide[key]=pair(key)
                return ' '.join(x+':u64' for x in pair(name))
            line=re.sub(r'\b(\w+)\s*:\s*u128\b',field,line)
        elif '=' in line:
            lhs,expr=(s.strip() for s in line.split('=',1))
            local=re.fullmatch(r'let\s+(\w+)\s*:\s*u128',lhs)
            narrow=re.fullmatch(r'narrow\((.*)\)',expr)
            if local or lhs in wide or narrow:
                check(not (local and narrow),'redundant narrowing')
                try:node=ast.parse(narrow[1] if narrow else expr,mode='eval').body
                except SyntaxError as exc:raise ValueError('invalid wide expression') from exc
                fused=ratio(node) if narrow and not shadowed else None
                if fused:
                    check(lhs not in wide,'expected scalar destination')
                    output.append(f'{lhs} = {fused}')
                    continue
                lo,hi=compute(node)
                if local:
                    key=ident(local[1])
                    check(key not in wide,'duplicate wide local')
                    wide[key]=pair(key)
                    x,y=wide[key]
                    output.extend([f'let {x} = {lo}',f'let {y} = {hi}'])
                elif narrow:
                    check(lhs not in wide,'expected scalar destination')
                    output.extend([f'require {hi} == 0',f'{lhs} = {lo}'])
                else:
                    check('.' in lhs,'cannot assign wide input or immutable local')
                    x,y=wide[lhs]
                    output.extend([f'{x} = {lo}',f'{y} = {hi}'])
                budget+=len(output)
                check(budget<MAX_SOURCE and len(output)<16384,'wide expansion limit')
                continue
        output.append(line)
    return '\n'.join(output)


def limb_op(op, left, right, bind, output, guard=None):
    """Shared checked two-word arithmetic. Operands are unsigned magnitudes."""
    a,h=left
    b,k=right
    if guard is None:
        guard=lambda cond:output.append("require "+cond)
    if isinstance(op,(ast.Add,ast.Sub)):
        lo=bind('0',True)
        if isinstance(op,ast.Add):
            hi=bind(f'{h}+{k}',True)
            output.extend([f'if {a} > {M}-{b}',f'{lo} = {a}-({M}-{b})-1',
                           f'{hi} = {hi}+1','else',f'{lo} = {a}+{b}','end'])
        else:
            hi=bind(f'{h}-{k}',True)
            output.extend([f'if {a} < {b}',f'{lo} = {M}-({b}-{a})+1',
                           f'{hi} = {hi}-1','else',f'{lo} = {a}-{b}','end'])
        return lo,hi
    if isinstance(op,ast.Mult):
        # Base 2^32 convolution. Any nonzero high-high product overflows.
        if h != '0' and k != '0':
            guard(f'{h}*{k} == 0')
        p=bind(f'({a}%{B})*({b}%{B})')
        u=bind(f'({a}/{B})*({b}%{B})+{p}/{B}')
        v=bind(f'({b}/{B})*({a}%{B})+{u}%{B}')
        lo=bind(f'({v}%{B})*{B}+{p}%{B}')
        hi=bind(f'({a}/{B})*({b}/{B})+{u}/{B}+{v}/{B}+{a}*{k}+{b}*{h}')
        return lo,hi
    check(isinstance(op,(ast.Div,ast.Mod)), 'unsupported wide operator')

    args=f'({a},{h},{b},{k})'
    if isinstance(op,ast.Mod):
        return bind('__rb17remlo'+args), ('0' if k=='0' else bind('__rb17remhi'+args))
    lo=bind('__rb17quot'+args)
    if k=='0':return lo,bind(f'{h}/{b}')
    high=bind('0',True)
    output.extend([f'if {k} == 0',f'{high} = {h}/{b}','end'])
    return lo,high
