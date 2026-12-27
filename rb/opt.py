"""Conservative unsigned interval proofs. Unknown means retain runtime checks."""
import ast, operator
MAX=(1<<64)-1
CALC={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
      ast.Div:operator.floordiv,ast.Mod:operator.mod,ast.BitAnd:operator.and_,
      ast.BitOr:operator.or_,ast.BitXor:operator.xor}

def bounds(node,facts):
    if isinstance(node,ast.Constant) and type(node.value)==int and 0<=node.value<=MAX:
        return node.value,node.value
    if isinstance(node,ast.Name):return facts.get(node.id)
    if not isinstance(node,ast.BinOp):return None
    a,b=bounds(node.left,facts),bounds(node.right,facts)
    if not a or not b:return None
    return binary_bounds(node,a,b,facts)

def binary_bounds(node,a,b,facts):
    """Bounds if the operation itself is total for the two operand ranges."""
    lo,hi=a
    x,y=b
    if isinstance(node.op,ast.Add):lo,hi=lo+x,hi+y
    elif isinstance(node.op,ast.Sub):
        lo,hi=lo-y,hi-x
        if isinstance(node.left,ast.Name) and isinstance(node.right,ast.Name):
            if ("ge",node.left.id,node.right.id) in facts:lo=max(0,lo)
    elif isinstance(node.op,ast.Mult):lo,hi=lo*x,hi*y
    elif isinstance(node.op,ast.Div) and x:lo,hi=lo//y,hi//x
    elif isinstance(node.op,ast.Mod) and x:lo,hi=0,y-1
    elif isinstance(node.op,ast.BitAnd):lo,hi=0,min(hi,y)
    elif isinstance(node.op,(ast.BitOr,ast.BitXor)):lo,hi=0,(1<<max(hi,y).bit_length())-1
    else:return None
    if 0<=lo<=hi<=MAX:return lo,hi

def learn(test,inputs,facts):
    left,right=test.left,test.comparators[0]
    if not isinstance(left,ast.Name) or left.id not in inputs:return
    if isinstance(right,ast.Name) and right.id in inputs:
        op=test.ops[0]
        if isinstance(op,(ast.Gt,ast.GtE,ast.Eq)):facts["ge",left.id,right.id]=True
        if isinstance(op,(ast.Lt,ast.LtE,ast.Eq)):facts["ge",right.id,left.id]=True
    if not isinstance(right,ast.Constant) or type(right.value)!=int:return
    lo,hi=facts.get(left.id,(0,MAX))
    k=right.value
    op=test.ops[0]
    if isinstance(op,ast.LtE):hi=min(hi,k)
    if isinstance(op,ast.Lt):hi=min(hi,k-1)
    if isinstance(op,ast.Gt):lo=max(lo,k+1)
    if isinstance(op,ast.GtE):lo=max(lo,k)
    if lo<=hi:facts[left.id]=lo,hi

class Fold(ast.NodeTransformer):
    def visit_BinOp(self,node):
        self.generic_visit(node)
        if type(node.op) in CALC and all(isinstance(t,ast.Constant) and type(t.value)==int and 0<=t.value<=MAX for t in (node.left,node.right)):
            try:v=CALC[type(node.op)](node.left.value,node.right.value)
            except ZeroDivisionError:return node
            if 0<=v<=MAX:return ast.Constant(v)
        return node


def prove(test, facts):
    """Sufficient interval conditions for a comparison over checked u64 expressions."""
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    a = bounds(test.left, facts)
    b = bounds(test.comparators[0], facts)
    if a is None or b is None:
        return False
    return {ast.Lt: a[1] < b[0], ast.LtE: a[1] <= b[0],
            ast.Gt: a[0] > b[1], ast.GtE: a[0] >= b[1],
            ast.Eq: a[0] == a[1] == b[0] == b[1],
            ast.NotEq: a[1] < b[0] or b[1] < a[0]}.get(type(test.ops[0]), False)
