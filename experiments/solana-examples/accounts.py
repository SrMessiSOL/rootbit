"""Fresh accounts and rent transfers in isolated VMs."""
from toggle import image,disc,Pubkey,LiteSVM,Keypair,M,Account,Instruction,Transaction,FailedTransactionMetadata
from pathlib import Path
import json,hashlib
from rb.dispatch import bundle
SYSTEM=Pubkey.default()
RENT=Pubkey.from_string('SysvarRent111111111111111111111111111111111')
ops={
 'create':('create-account','ARVNCsYKDQsCLHbwUTJLpFXVrJdjhWZStyzvxmKe2xHi'),
 'visits':('program-derived-addresses','oCCQRZyAbVxujyd8m57MPmDzZDmy2FoKW4ULS7KofCE'),
 'new_page':('program-derived-addresses','oCCQRZyAbVxujyd8m57MPmDzZDmy2FoKW4ULS7KofCE'),
 'favorites':('favorites','ww9C83noARSQVBnqmCUmaVdbJjmiwcV9j2LkXYMoUCV'),
 'fund':('pda-rent-payer','7Hm9nsYVuBZ9rf8z9AMUHreZRv8Q4vLhqwdVTCawRZtA')}
def u(n,width=8):return n.to_bytes(width,'little')
def string(s):return u(len(s),4)+s
def program(k,op):
    if k=='rootbit' and op in ('visits','new_page'):
        return bundle([(0,Path('new_page.root').read_text()),(1,Path('visits.root').read_text())],decode_first=True,register_alloc=True,typed_ranges=True,compact_math=True)
    return image(k,ops[op][0],op)
def run(k,op,case,blob):
    vm=LiteSVM()
    pid=Pubkey.from_string(ops[op][1])
    vm.add_program(pid,blob)
    fee,user,new=[Keypair.from_seed(bytes([i])*32) for i in (29,30,31)]
    vm.airdrop(fee.pubkey(),1000000000)
    root=k=='rootbit'
    anchor=k=='anchor'
    pin=k=='pinocchio'
    payer=user.pubkey()
    src=payer
    dst=new.pubkey()
    balance=50000000
    vm.set_account(payer,Account(balance,b'',SYSTEM))
    system=M(SYSTEM,False,False)
    rent=M(RENT,False,False)
    extra=[rent] if root else []
    minimum=vm.minimum_balance_for_rent_exemption
    keys=[fee]
    sign=case!='unsigned'
    if op not in ('fund','visits') and sign:keys.append(user)
    pay=M(payer,sign,True)
    owner=pid
    data=b''
    expected=True
    if op=='create':
        owner=SYSTEM
        wire=string(b'Rootbit')+string(b'Solana')
        data=bytes(len(wire))
        args=u(len(wire)) if root else (disc('global:create_system_account') if anchor else b'')+wire
        keys.append(new)
        metas=[pay,M(dst,True,True),system]+extra
    elif op in ('visits','new_page'):
        dst,bump=Pubkey.find_program_address([b'page_visits',bytes(payer)],pid)
        if case=='wrong_pda':dst=new.pubkey()
        data=(disc('account:PageVisits') if anchor else b'')+u(0,4)+bytes([0 if pin or k=='native' else bump])
        if op=='visits':
            data=(disc('account:PageVisits') if anchor else b'')+u(41,4)+bytes([bump])
            vm.set_account(dst,Account(3000000,data,pid))
            data=data[:-5]+u(42,4)+data[-1:]
            args=disc('global:increment_page_visits') if anchor else (b'' if k=='native' else bytes([1]))
            metas=([M(payer,False,False)] if anchor or root else [])+[M(dst,False,case!='readonly')]
            expected=case=='success' or (case=='wrong_pda' and k in ('native','pinocchio'))
        else:
            args=disc('global:create_page_visits') if anchor else (b'\0' if root else (b'\0' if pin else b'')+u(0,4)+bytes([bump]))
            metas=([pay,M(dst,False,True)] if root or anchor else [M(dst,False,True),M(payer,False,False),pay])+[system]+extra
    elif op=='favorites':
        dst,bump=Pubkey.find_program_address([b'favorites' if anchor else b'favorite',bytes(payer)],pid)
        if case=='wrong_pda':dst=new.pubkey()
        hobbies=[s.ljust(16) for s in (b'programming',b'football',b'music',b'reading')]
        color=b'emerald!'
        packed=u(42)+color+b''.join(hobbies)
        borsh=u(42)+string(color)+u(4,4)+b''.join(map(string,hobbies))
        data=packed if root or pin else (disc('account:Favorites') if anchor else b'')+borsh
        args=(disc('global:set_favorites')+borsh if anchor else b'\0'+borsh if k=='native' else b'\1'+(bytes([bump]) if pin else b'')+packed)
        metas=[pay,M(dst,False,True),system]+extra
    elif op=='fund':
        src,bump=Pubkey.find_program_address([b'rent_vault'],pid)
        if case=='wrong_pda':src=payer
        vm.set_account(src,Account(balance,b'',SYSTEM if anchor else pid))
        owner=SYSTEM
        args=disc('global:create_new_account') if anchor else b'\1'+(u(minimum(0)) if root else bytes([bump]) if pin else b'')
        metas=[M(dst,anchor,True),M(src,False,True),system]+extra
        if anchor:keys.append(new)
    if op!='visits':expected=case=='success'
    if case=='occupied':vm.set_account(dst,Account(2000000,b'',SYSTEM))
    before=vm.get_account(src),vm.get_account(dst)
    tx=Transaction.new_signed_with_payer([Instruction(pid,args,metas)],fee.pubkey(),keys,vm.latest_blockhash())
    res=vm.send_transaction(tx)
    fail=isinstance(res,FailedTransactionMetadata)
    meta=res.meta() if fail else res
    a,b=vm.get_account(src),vm.get_account(dst)
    ok=fail!=expected
    if fail:ok=ok and (a,b)==before
    else:
        if anchor and op=='favorites':data=data.ljust(len(b.data),b'\0')
        value=3000000 if op=='visits' else minimum(len(data))
        ok=ok and b is not None and b.data==data and b.owner==owner and b.lamports==value and a.lamports==balance-(0 if op=='visits' else value)
    return dict(operation=op,framework=k,case=case,match=ok,cu=meta.compute_units_consumed(),bytes=len(blob),
        error=str(res.err()) if fail else None,logs=meta.logs(),sha256=hashlib.sha256(blob).hexdigest())
if __name__=='__main__':
    rows=[]
    for op in ops:
        for k in ('rootbit','anchor','pinocchio','native'):
            blob=program(k,op)
            cases=['success']
            if op!='create':cases.append('wrong_pda')
            if op not in ('visits','fund'):cases.append('unsigned')
            if op=='visits':cases.append('readonly')
            if op=='create':cases.append('occupied')
            for case in cases:
                r=run(k,op,case,blob)
                rows.append(r)
                if case=='success' or not r['match']:print(op,k,case,r['cu'],r['match'],r['error'])
    Path('accounts-results.json').write_text(json.dumps(rows,indent=2))
    if not all(x['match'] for x in rows):raise ValueError('unexpected account effects')
