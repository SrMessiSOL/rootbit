from extensions import *
from multi_cpi import setup
from refunds import trial_refund, chained_refund
from toggle import image

def account_bundle():
    routes=[]
    for tag,name,size in [(7,'immutable_owner',170),(8,'memo_transfer',171)]:
        src=Path('tokens',name+'.root').read_text().replace('account payer signer','account payer signer mut')
        src=src[:src.index('require tag')]+f'''callee system "11111111111111111111111111111111"
account rent rentvar
require tag == {tag}
require wallet.lamports == 0
let funds:u64 = {128+size} * rent.per_byte
invoke(system,[write_sign(payer),write_sign(wallet)],[u8(0),u8(0),u8(0),u8(0),u64(funds),u64({size}),pubkey(spl.key)])
'''+src[src.index('invoke('):]
        routes.append((tag,src))
    return bundle(routes,decode_first=True,register_alloc=True,typed_ranges=True,compact_math=True)

def run():
    rows=[]
    for k in ('once','chained','pinocchio'):
        pin=k=='pinocchio'
        blob=ref('token-2022/extensions',k) if pin else chained_program(k=='once')
        for tag in range(7):
            for case in ('success','six','unsigned','occupied'):
                rows.append(trial(tag,k,case,blob))
        if k!='chained':
            wallet=blob if pin else account_bundle()
            for tag in (7,8):
                for case in ('success','unsigned','occupied'):
                    rows.append(setup(tag,k,case,wallet))
        refund=ref('escrow',k) if pin else chained_refund() if k=='chained' else image('rootbit','','tokens/refund_once')
        for case in ('success','empty','unsigned','wrong_destination','close_denied'):
            rows.append(trial_refund(k,case,refund))
    if not all(r['match'] and (r['framework']!='once' or r['instructions']==1) for r in rows):
        raise ValueError('single instruction mismatch')
    Path('once-results.json').write_text(json.dumps(rows,indent=2))
    print(len(rows),'passed')
if __name__=='__main__':run()
