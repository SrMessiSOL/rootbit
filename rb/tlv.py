"""Solana Token-2022 TLV readers. Layout identifiers from interface 2.1.0."""
import ast
from .language import check

NAMES="""TransferFeeConfig TransferFeeAmount MintCloseAuthority ConfidentialTransferMint
ConfidentialTransferAccount DefaultAccountState ImmutableOwner MemoTransfer NonTransferable
InterestBearingConfig CpiGuard PermanentDelegate NonTransferableAccount TransferHook
TransferHookAccount ConfidentialTransferFeeConfig ConfidentialTransferFeeAmount MetadataPointer
TokenMetadata GroupPointer TokenGroup GroupMemberPointer TokenGroupMember ConfidentialMintBurn
ScaledUiAmount Pausable PausableAccount""".split()
ACCOUNT={2,5,7,8,11,13,15,17,27}

def emit(c,node):
    width={"has_extension":0,"extension_u8":1,"extension_u16":2,"extension_u64":8}[node.func.id.removesuffix("_compat")]
    compatible = node.func.id.endswith("_compat")
    check(not node.keywords and len(node.args)==(3 if width else 2),"invalid extension query")
    acc,name=node.args[:2]
    check(isinstance(acc,ast.Name) and isinstance(name,ast.Name) and name.id in NAMES,"expected account and extension name")
    a=c.account(acc.id)
    kind=NAMES.index(name.id)+1
    check(("token2022" if kind in ACCOUNT else "mint2022") in a.flags,"wrong Token-2022 extension scope")
    offset=0
    if width:
        n=node.args[2]
        check(isinstance(n,ast.Constant) and type(n.value)==int and 0<=n.value<=32760,"expected constant payload offset")
        offset=n.value
    # r2 record pointer, r3 bytes remaining, r4 temporary, r5 steps.
    base=c.base(a)
    c.load(3,base,80)
    c.pointer(2,base,88+166)
    absent,loop,found,done=[c.label() for _ in range(4)]
    c.branch("<",3,166,absent)
    c.alu("-",3,166)
    c.const(5,len(NAMES)+1)
    c.mark(loop)
    if c.typed_integers or compatible or width == 2:
        c.branch("==",3,0,absent)
        c.check("<",3,2,7)
    else:
        c.branch("<",3,2,absent)
    c.load(4,2,0,2)
    c.branch("==",4,0,absent)
    if not compatible:
        c.check(">",4,len(NAMES),7)
    c.check("<",3,4,7)
    c.alu("-",3,4)
    c.branch("==",4,kind,found)
    c.load(4,2,2,2)
    c.check("<",3,4,7,reg=True)
    c.alu("-",3,4,reg=True)
    c.alu("+",2,4)
    c.alu("+",2,4,reg=True)
    c.alu("-",5,1)
    c.check("==",5,0,7)
    c.repeat_bounds[len(c.insns)]=len(NAMES)
    c.branch("!=",5,0,loop)
    c.mark(found)
    c.load(4,2,2,2)
    c.check("<",3,4,7,reg=True)
    if width:
        c.check("<",4,offset+width,7)
        c.load(2,2,4+offset,width)
    else:c.const(2,1)
    c.jump(done)
    c.mark(absent)
    if width:c.jump(c.error(7))
    else:c.const(2,0)
    c.mark(done)
