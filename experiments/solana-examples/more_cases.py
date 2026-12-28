from extensions import *
from toggle import image
from catalog import projects
from token_apps import CLOCK

def reference(path):
    item,=projects[path]
    return Path('artifacts',path,item['elf']).read_bytes()

def check(name,k,case,blob):
    vm=LiteSVM()
    pid={'rate':Pubkey.from_string('8uuAoanxj1GtA2fS1fpkA4qA79w7se4cmuMvGH2zkWKr'),
         'cancel':Pubkey.from_string('21ocGLz9gwTrRDFHpYrBJQiEnCGsGtCHcUUPVnjPvLn8'),
         'lock':Pubkey.from_string('wCupoZtR1g1NXRRVELe5KqFgayyEteVKKxEerxugvxA'),
         'withdraw':Pubkey.from_string('Bv65bJKK9kwTERuyHdCrXqWf2gKBFwkTx2rnscXaBZsS')}.get(name,PID)
    vm.add_program(pid,blob)
    fee,user,key=[Keypair.from_seed(bytes([i])*32) for i in (65,66,67)]
    payer,mint=user.pubkey(),key.pubkey()
    vm.airdrop(payer,10**8)
    vm.airdrop(fee.pubkey(),10**9)
    signed=case!='unsigned'
    actor=M(payer,signed,True)
    root=k=='rootbit'
    ix=[]
    signers=[fee]+([user] if signed else [])
    def add(metas,args):ix.append(Instruction(pid,args,metas))
    def acc(d,owner):return Account(vm.minimum_balance_for_rent_exemption(len(d)),d,owner)
    cost=0
    if name in ('lock','withdraw'):
        def derive(*seeds):return Pubkey.find_program_address(list(seeds),pid)
        event=derive(b'event_authority')[0]
        admin=fee.pubkey() if case=='wrong_admin' else payer
        if name=='lock':
            config,bump=derive(b'config')
            deadline=vm.get_clock().unix_timestamp+int(case=='early')
            data=bytes([0,bump,int(case=='locked')])+bytes(admin)+u(deadline)+bytes(60)
            vm.set_account(config,acc(data,pid))
            changes={config:acc(data[:2]+bytes([1])+data[3:],pid)}
            add([actor,rw(config)]+([ro(CLOCK)] if root else [ro(event),ro(pid)]),bytes([2]))
        else:
            pool,bump=derive(b'pool',bytes(payer))
            vault=derive(b'vault',bytes(payer))[0]
            data=bytes([0,bump,1])+bytes(admin)+bytes(mint)+bytes(32)+u(100)+u(4)+u(2)+u(100)+u(10000,4)+bytes(28)
            vm.set_account(pool,acc(data,pid))
            floor=vm.minimum_balance_for_rent_exemption(0)
            vm.set_account(vault,Account(floor+500,b'',pid))
            amount=301 if case=='excess' else 0 if case=='zero' else 300
            cost=-amount
            changes={vault:Account(floor+500-amount,b'',pid)}
            add([actor,ro(pool),rw(vault)]+([ro(RENT)] if root else [ro(event),ro(pid)]),bytes([4])+u(amount))
    elif name=='cancel':
        vault=mint
        proposal=Pubkey.find_program_address([b'proposal',bytes(vault),u(5)],pid)[0]
        admin=fee.pubkey() if case=='wrong_admin' else payer
        vm.set_account(vault,acc(bytes([1,1])+bytes(admin)+u(10)+u(6),pid))
        data=bytes([2,1])+bytes(payer if case=='wrong_vault' else vault)+u(5)+bytes(41)
        vm.set_account(proposal,acc(data,pid))
        cost=-acc(data,pid).lamports
        changes={proposal:None}
        add([actor,ro(vault),rw(proposal)],bytes([3])+(u(5) if root else b''))
    elif name=='rate':
        vault,bump=Pubkey.find_program_address([b'vault',bytes(payer),u(3)],pid)
        dest=ata(vault,mint)
        vm.set_account(mint,acc(mint_data(payer,0,6),SPL))
        cap=0 if case=='zero' else 100
        period=0 if case=='period' else 30
        first=bytes([0])+u(cap)+u(60)
        second=bytes([1])+u(2)+u(period)
        data=bytes([1,1,bump])+u(3)+bytes(payer)+bytes(mint)+u(vm.get_clock().unix_timestamp)+first+u(cap)+u(0)+second+u(2)+u(0)
        changes={vault:acc(data,pid),dest:acc(token_data(mint,vault,0),SPL)}
        cost=sum(a.lamports for a in changes.values())
        args=bytes(1)+u(3)+first+second
        if root and signed:ix.append(Instruction(ATA,bytes([1]),[actor,rw(dest),ro(vault),ro(mint),ro(SYSTEM),ro(SPL)]))
        add([actor,rw(vault),ro(mint),rw(dest),ro(SPL)]+([ro(SYSTEM),ro(RENT),ro(CLOCK)] if root else [ro(ATA),ro(SYSTEM)]),args)
    else:
        group=name=='group'
        if group:
            mint=Pubkey.find_program_address([b'group'],pid)[0]
            fresh=rw(mint)
        else:
            fresh=M(mint,True,True)
            signers.append(key)
        if case=='occupied':vm.set_account(mint,acc(mint_data(payer,0,2),TOKEN))
        strings=b''.join(u(len(b),4)+b for b in (b'Rootbit',b'RBT',b'abcde'))
        if root:
            add([actor,fresh,ro(TOKEN),ro(SYSTEM),ro(RENT)],bytes([40 if group else 39]))
            if not group:
                ix.append(Instruction(TOKEN,disc('spl_token_metadata_interface:initialize_account')+strings,[rw(mint),ro(payer),ro(mint),actor]))
        else:add([actor,fresh,ro(TOKEN),ro(SYSTEM)],disc('global:initialize_'+name)+(b'' if group else strings))
        owner=mint if group else payer
        base=mint_data(owner,0,2)
        if not group:base=base[:46]+bytes(36)
        d=base+bytes(83)+bytes([1,20 if group else 18,0,64,0])+bytes(owner)+bytes(mint)
        cost=vm.minimum_balance_for_rent_exemption(234)
        if not group:
            md=bytes(payer)+bytes(mint)+strings+u(0,4)
            d+=u(19,2)+u(len(md),2)+md
            cost+=vm.minimum_balance_for_rent_exemption(len(md)+12)
        changes={mint:Account(cost,d,TOKEN)}
    initial={m.pubkey:vm.get_account(m.pubkey) for i in ix for m in i.accounts if m.is_writable}
    wanted=initial.copy()
    if case=='success':
        wanted.update(changes)
        wanted[payer]=Account(10**8-cost,b'',SYSTEM)
    tx=Transaction.new_signed_with_payer(ix,fee.pubkey(),signers,vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    info=result.meta() if failed else result
    ok=failed==(case!='success') and all(vm.get_account(p)==a for p,a in wanted.items())
    if not ok:
        print(name,k,case,info.logs()[-3:])
        for p,a in wanted.items():
            b=vm.get_account(p)
            if a and b and a!=b:print(a.lamports,b.lamports,len(a.data),len(b.data),[(j,x,y) for j,(x,y) in enumerate(zip(a.data,b.data)) if x!=y][:3])
    return dict(operation=name,framework=k,case=case,match=ok,cu=info.compute_units_consumed(),tx_bytes=len(bytes(tx)),instructions=len(ix),bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),error=str(result.err()) if failed else None,logs=info.logs())

if __name__=='__main__':
    rows=[]
    for op,cases in [('lock',['early','locked','wrong_admin']),('withdraw',['zero','excess','wrong_admin']),('cancel',['wrong_admin','wrong_vault']),('rate',['zero','period']),('group',['occupied']),('metadata',['occupied'])]:
        path={'lock':'games/world-cup/pinocchio','withdraw':'games/gacha/pinocchio','cancel':'security/timelock/pinocchio','rate':'security/rate-limit/pinocchio'}.get(op,'tokens/token-2022/extensions/anchor')
        for k in ('rootbit',path.split('/')[-1]):
            blob=image(k,'','more/'+op) if k=='rootbit' else reference(path)
            for c in ['success','unsigned']+cases:rows.append(check(op,k,c,blob))
    assert all(r['match'] for r in rows)
    Path('more-results.json').write_text(json.dumps(rows,indent=2))
