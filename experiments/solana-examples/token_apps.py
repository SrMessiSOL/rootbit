from spl_cases import *
from toggle import image

apps={
 'admin_mint':('token-metadata',str(METADATA),'mint_token',['cold','wrong_authority','unsigned']),
 'amm':('token-swap','UPxp2moQFWsGqfFd3ynqG2W9mj9CTjH68NN2bYUAqV1','create_amm',['zero','limit','wrong_pda','unsigned']),
 'amend':('merkle-tree-token-claimer','GTCPuHiGookQVSAgGc7CzBiFYPytjVAq6vdCV3NnZoHa','update_tree',['claimed','wrong_authority','unsigned']),
 'delegate':('external-delegate-token-master','FYPkt5VWMvtyWZDMGCwoKFkE3wXTzphicTpnNGuHWVbD','authority_transfer',['overdraw','wrong_authority','unsigned']),
 'fundraiser':('token-fundraiser','Eoiuq1dXvHxh6dLx3wh9gj8kSAUpga11krTrbfF5XYsC','initialize',['zero','nine','below','below_zero','below_nine'])}
CLOCK=Pubkey.from_string('SysvarC1ock11111111111111111111111111111111')

def run(op,k,case,blob):
    _,address,method,_=apps[op]
    pid=Pubkey.from_string(address)
    root=k=='rootbit'
    vm=LiteSVM()
    vm.add_program(pid,blob)
    fee,user,*keys=[Keypair.from_seed(bytes([i])*32) for i in range(10,17)]
    mint,admin,src,dst,uid=[x.pubkey() for x in keys]
    who=user.pubkey()
    signed=case!='unsigned'
    auth=admin if case=='wrong_authority' else who
    vm.airdrop(fee.pubkey(),10**9)
    vm.airdrop(who,10**8)
    def acc(data,owner=pid):return Account(vm.minimum_balance_for_rent_exemption(len(data)),data,owner)
    def derive(*args):return Pubkey.find_program_address(list(args),pid)
    decimals=0 if case.endswith('zero') else 9 if case.endswith('nine') else 6
    vm.set_account(mint,acc(mint_data(who,1005,decimals),SPL))
    ix=[]
    updates={}
    cost=0
    if op=='admin_mint':
        mint,_=derive(b'mint')
        config,_=derive(b'mint_config')
        wallet=ata(who,mint)
        vm.set_account(config,acc(disc('account:MintConfig')+bytes(auth)))
        def minted(n):
            return {mint:acc(mint_data(mint,n,9),SPL),wallet:acc(token_data(mint,who,n),SPL)}
        for p,a in minted(0).items():
            if case!='cold' or p!=wallet:vm.set_account(p,a)
        if case=='cold':
            cost=minted(0)[wallet].lamports
            if root:ix.append(Instruction(ATA,bytes([1]),[M(who,True,True),rw(wallet),ro(who),ro(mint),ro(SYSTEM),ro(SPL)]))
        updates=minted(42*10**9)
        args=u(42*10**9)+bytes([9]) if root else u(42)
        metas=[M(who,signed,True),rw(mint),ro(config),rw(wallet),ro(SPL)]+([] if root else [ro(ATA),ro(SYSTEM)])
    elif op=='amm':
        pool,_=derive(bytes(uid))
        if case=='wrong_pda':pool=dst
        rate={'zero':0,'limit':10000}.get(case,9999)
        args=bytes(uid)+u(rate,2)
        metas=[rw(pool),ro(admin),M(who,signed,True),ro(SYSTEM)]+([ro(RENT)] if root else [])
        updates[pool]=acc(disc('account:Amm')+bytes(uid)+bytes(admin)+u(rate,2))
        cost=updates[pool].lamports
    elif op=='amend':
        state,bump=derive(b'merkle_tree',bytes(mint))
        def tree(value):
            return acc(disc('account:AirdropState')+value+bytes(auth)+bytes(mint)+u(50)+u(int(case=='claimed'))+bytes([bump]))
        vm.set_account(state,tree(bytes(32)))
        args=bytes(uid)
        updates[state]=tree(args)
        metas=[rw(state),ro(mint),M(who,signed,False)]+([ro(SPL)] if root else [])
    elif op=='delegate':
        custody,_=derive(bytes(uid))
        vm.set_account(uid,acc(disc('account:UserAccount')+bytes(auth)+bytes(20)+u(7)))
        def balances(n):
            return {src:acc(token_data(mint,custody,1000-n),SPL),dst:acc(token_data(mint,admin,5+n),SPL)}
        for p,a in balances(0).items():vm.set_account(p,a)
        args=u(1001 if case=='overdraw' else 42)
        updates=balances(42)
        metas=[ro(uid),M(who,signed,False),rw(src),rw(dst),ro(custody),ro(SPL)]
    else:
        campaign,bump=derive(b'fundraiser',bytes(who))
        vault=ata(campaign,mint)
        goal=3**decimals-int(case.startswith('below'))
        args=u(goal)+u(14,2)
        maker=M(who,True,True)
        metas=[maker,ro(mint),rw(campaign)]
        if root:
            ix.append(Instruction(ATA,bytes(1),[maker,rw(vault),ro(campaign),ro(mint),ro(SYSTEM),ro(SPL)]))
            metas.extend([ro(vault),ro(SYSTEM),ro(SPL),ro(RENT),ro(CLOCK)])
        else:metas.extend([rw(vault),ro(SYSTEM),ro(SPL),ro(ATA)])
        start=vm.get_clock().unix_timestamp.to_bytes(8,'little',signed=True)
        updates[campaign]=acc(disc('account:Fundraiser')+bytes(who)+bytes(mint)+u(goal)+u(0)+start+u(14,2)+bytes([bump]))
        updates[vault]=acc(token_data(mint,campaign,0),SPL)
        cost=sum(a.lamports for a in updates.values())
    ix.append(Instruction(pid,(b'' if root else disc('global:'+method))+args,metas))
    expected={m.pubkey:vm.get_account(m.pubkey) for i in ix for m in i.accounts}
    valid=case in ('success','zero','nine','cold')
    if valid:
        expected.update(updates)
        if cost:expected[who]=Account(10**8-cost,b'',SYSTEM)
    result=vm.send_transaction(Transaction.new_signed_with_payer(ix,fee.pubkey(),[fee]+([user] if signed else []),vm.latest_blockhash()))
    failed=isinstance(result,FailedTransactionMetadata)
    meta=result.meta() if failed else result
    diffs=[str(p) for p,a in expected.items() if vm.get_account(p)!=a]
    err=str(result.err()) if failed else None
    ok=failed!=valid and not diffs and (not failed or f'InstructionError(({len(ix)-1},' in err)
    return dict(operation=op,framework=k,case=case,match=ok,bytes=len(blob),cu=meta.compute_units_consumed(),
                sha256=hashlib.sha256(blob).hexdigest(),error=err,diffs=diffs,logs=meta.logs())

if __name__=='__main__':
    rows=[]
    for op,(project,_,_,cases) in apps.items():
        for k in ['rootbit','anchor']:
            blob=image(k,'','tokens/'+op) if k=='rootbit' else ref(project,k)
            for case in ['success']+cases:
                row=run(op,k,case,blob)
                rows.append(row)
                if case=='success' or not row['match']:print(op,k,case,row['cu'],row['error'],row['diffs'],row['logs'][-4:-2])
    Path('apps-results.json').write_text(json.dumps(rows,indent=2))
    assert all(r['match'] for r in rows)
