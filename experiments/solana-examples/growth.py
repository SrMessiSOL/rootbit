"""Compare profile growth and exact rent shortfall with framework-specific layouts."""
from accounts import *
from toggle import image
from solders.account import Account

def trial(kind,blob,case):
    vm=LiteSVM()
    pid=Pubkey.from_string('BHBPyVoMppXAFcJDiuZ4Pr7J6fq4Si6ihAJ1omvFkd6Q')
    vm.add_program(pid,blob)
    fee,user=[Keypair.from_seed(bytes([i])*32) for i in (61,62)]
    vm.airdrop(fee.pubkey(),1000000000)
    payer=user.pubkey()
    page=Pubkey.find_program_address([b'profile',bytes(payer)],pid)[0]
    if case=='wrong_pda':page=Pubkey.from_bytes(bytes([23])*32)
    addr=string(b'Explorer')+bytes([1])+string(b'Road')+string(b'Town')
    region=b'BuenosAI'
    postfix=region+u(1416,4)
    sign=case!='unsigned'
    metas=[M(page,False,True),M(payer,sign,True),M(SYSTEM,False,False)]
    if kind=='native':
        before=b'\0'+addr
        after=b'\1'+addr+string(region)+u(1416,4)
        args=b'\1'+after[len(before):]
    elif kind=='anchor':
        before=disc('account:Profile')+bytes(payer)+addr+string(b'')
        after=before[:-4]+string(b'abcdefghijkl')
        args=disc('global:realloc')+after[len(before)-4:]
        metas[0],metas[1]=metas[1],metas[0]
    else:
        before=bytes(range(49))
        after=before+postfix
        args=b'\2'+postfix
        if kind=='rootbit':metas.append(M(RENT,False,False))
    if case=='bad_size':before=before[:-1]
    minimum=vm.minimum_balance_for_rent_exemption
    funding=minimum(len(before))
    if case=='prefunded':funding=minimum(len(after))+10000
    initial=Account(funding,before,pid)
    vm.set_account(page,initial)
    vm.set_account(payer,Account(10000000,b'',SYSTEM))
    tx=Transaction.new_signed_with_payer([Instruction(pid,args,metas)],fee.pubkey(),[fee,user] if sign else [fee],vm.latest_blockhash())
    res=vm.send_transaction(tx)
    fail=isinstance(res,FailedTransactionMetadata)
    meta=res.meta() if fail else res
    success=case in ('success','prefunded')
    final=max(funding,minimum(len(after)))
    ok=success!=fail and vm.get_account(page)==(Account(final,after,pid) if success else initial)
    ok=ok and vm.get_balance(payer)==10000000-(final-funding if success else 0)
    return dict(operation='grow',case=case,framework=kind,bytes=len(blob),cu=meta.compute_units_consumed(),
                match=ok,error=str(res.err()) if fail else None,logs=meta.logs(),sha256=hashlib.sha256(blob).hexdigest())

if __name__=='__main__':
    rows=[]
    for kind in ('rootbit','pinocchio','native','anchor'):
        blob=image(kind,'account-lifecycle','grow')
        for case in ('success','prefunded','bad_size','wrong_pda','unsigned'):
            r=trial(kind,blob,case)
            rows.append(r)
            if not r['match'] or case=='success':print(kind,case,r['cu'],r['match'],r['error'],r['logs'][-3:] if not r['match'] else '')
    Path('growth-results.json').write_text(json.dumps(rows,indent=2))
    if not all(r['match'] for r in rows):raise ValueError('unexpected growth')
