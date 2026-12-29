"""Offline SPL Token fixtures. Never load user accounts or a network client."""
from accounts import SYSTEM,RENT,u
from toggle import disc,Pubkey,LiteSVM,Keypair,Account,M,Instruction,Transaction,FailedTransactionMetadata
from token_build import token_bundle
from catalog import projects
import hashlib,json,sys
from pathlib import Path

SPL=Pubkey.from_string('TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA')
ATA=Pubkey.from_string('ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL')
TRANSFER=Pubkey.from_string('nHi9DdNjuupjQ3c8AJU9sChB5gLbZvTLsJQouY4hU67')
METADATA=Pubkey.from_string('5AiWy7NCz7dVjgsiZpUCYCf2MMh9VQSy5d6xW1ohAUy2')
def ata(w,m):return Pubkey.find_program_address([bytes(w),bytes(SPL),bytes(m)],ATA)[0]
def ro(x):return M(x,False,False)
def rw(x):return M(x,False,True)
def mint_data(owner,supply,decimals):
    opt=u(1,4)+bytes(owner)
    return opt+u(supply)+bytes([decimals,1])+opt
def token_data(m,owner,balance):
    return bytes(m)+bytes(owner)+u(balance)+bytes(36)+b'\1'+bytes(56)
def ref(project,k):
    path='tokens/'+project+'/'+k
    one,=projects[path]
    return Path('artifacts',path,one['elf']).read_bytes()

def trial(k,op,case,blob):
    vm=LiteSVM()
    pid=METADATA if op in ('authority','mint_one') else TRANSFER
    vm.add_program(pid,blob)
    root=k=='rootbit'
    pin=k=='pinocchio'
    anchor=k=='anchor'
    fee,user,mint_key,recv=[Keypair.from_seed(bytes([i])*32) for i in range(81,85)]
    sender,mint,recipient=user.pubkey(),mint_key.pubkey(),recv.pubkey()
    vm.airdrop(fee.pubkey(),1000000000)
    vm.airdrop(sender,100000000)
    vm.airdrop(recipient,3000000)
    if op=='mint_one':recipient=sender
    if op=='issue' and case=='cold':recipient=fee.pubkey()
    authority,bump=Pubkey.find_program_address([b'mint_authority',bytes(sender)],pid)
    if case=='wrong_pda':authority=recv.pubkey()
    source,dest=ata(sender,mint),ata(recipient,mint)
    decimals=0 if op=='mint_one' else 6
    amount=1001 if case=='overdraw' else 0 if case=='zero' else 1 if op=='mint_one' else 42
    units=amount
    amount*=10**decimals
    issued=1000*10**decimals if op=='transfer' else 0
    mint_owner=authority if op=='mint_one' else sender
    if case=='wrong_authority':mint_owner=fee.pubkey()
    def spl(data):return Account(vm.minimum_balance_for_rent_exemption(len(data)),data,SPL)
    if op not in ('authority','create'):
        vm.set_account(mint,spl(mint_data(mint_owner,issued,decimals)))
        if op=='transfer':vm.set_account(source,spl(token_data(mint,sender,issued)))
        if case!="cold":vm.set_account(dest,spl(token_data(mint,recipient,0)))
    if op=='mint_one':
        vm.set_account(authority,Account(vm.minimum_balance_for_rent_exemption(1),bytes([bump]),pid))
    if case=='occupied':vm.set_account(mint,Account(3000000,b'',SYSTEM))
    valid=case in ('success','zero','cold','idempotent') or (pin and op=='create' and case=='unsigned')
    sign=case!='unsigned'
    actor=M(sender,sign,True)
    payer=M(fee.pubkey(),True,True)
    signers=[fee]+([user] if sign else [])
    token,system,associated,rent=map(ro,(SPL,SYSTEM,ATA,RENT))
    ix=[]
    if case in ('cold','idempotent') and root:
        ix.append(Instruction(ATA,bytes([1]),[actor,rw(dest),ro(recipient),ro(mint),system,token]))
    def add(metas,args):ix.append(Instruction(pid,args,metas))
    if op=='create':
        fresh=M(mint,True,True)
        signers.append(mint_key)
        if root:
            add([actor,fresh,system,token,rent],b'\0')
            add([fresh,actor,token],bytes([1,decimals]) if case!='rollback' else b'\1')
        else:add([fresh,actor,payer,system,token],bytes([0,decimals]))
    elif op=='authority':
        add([rw(authority),actor,system]+([rent] if root else []),b'\4' if root else b'\1'+(bytes([bump]) if pin else b''))
    elif op=='mint_one':
        add([rw(mint),rw(dest),ro(authority),actor,token],b'\5')
    elif op=='issue':
        if root:add([rw(mint),rw(dest),actor,ro(recipient),token],b'\2'+u(amount)+bytes([decimals]))
        elif anchor:add([actor,ro(recipient),rw(mint),rw(dest),token,associated,system],disc('global:mint_token')+u(units))
        elif pin:add([rw(mint),rw(dest),actor,payer,ro(recipient),system,token,associated],b'\1'+u(amount))
        else:add([rw(mint),actor,rw(dest),payer,system,token,associated],b'\2'+u(amount))
    elif op=='transfer':
        if root:add([rw(source),ro(mint),rw(dest),actor,ro(recipient),token],b'\3'+u(amount)+bytes([decimals]))
        elif anchor:add([actor,ro(recipient),rw(mint),rw(source),rw(dest),token,associated,system],disc('global:transfer_tokens')+u(units))
        else:add([ro(mint),rw(source),rw(dest),actor,ro(recipient),payer,system,token,associated],bytes([2 if pin else 3])+u(amount))
    touched={m.pubkey for inst in ix for m in inst.accounts if m.is_writable and m.pubkey!=fee.pubkey()}
    before={p:vm.get_account(p) for p in touched}
    res=vm.send_transaction(Transaction.new_signed_with_payer(ix,fee.pubkey(),signers,vm.latest_blockhash()))
    failed=isinstance(res,FailedTransactionMetadata)
    meta=res.meta() if failed else res
    expected=dict(before)
    if valid:
        if op in ('create','authority'):
            key,acc=(mint,spl(mint_data(sender,0,decimals))) if op=='create' else (authority,Account(vm.minimum_balance_for_rent_exemption(1),bytes([bump]),pid))
            expected[key]=acc
            if root or op=='authority':expected[sender]=Account(before[sender].lamports-acc.lamports,b'',SYSTEM)
        else:
            expected[dest]=spl(token_data(mint,recipient,amount))
            if op=='transfer':expected[source]=spl(token_data(mint,sender,issued-amount))
            else:expected[mint]=spl(mint_data(mint_owner,amount,decimals))
    if case=='cold':
        rent_cost=expected[dest].lamports
        if root or anchor:
            expected[sender]=Account(before[sender].lamports-rent_cost,b'',SYSTEM)
        expected[fee.pubkey()]=Account(10**9-10000-(0 if root or anchor else rent_cost),b'',SYSTEM)
        touched.add(fee.pubkey())
    if case=='rollback':assert 'InstructionError((1,' in str(res.err())
    after={p:vm.get_account(p) for p in touched}
    diffs=[str(p) for p in touched if expected[p]!=after[p]]
    return dict(framework=k,operation=op,case=case,match=(valid!=failed and not diffs),cu=meta.compute_units_consumed(),
                error=str(res.err()) if failed else None,logs=meta.logs(),diffs=diffs,bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest())

def main():
    rows=[]
    root=token_bundle()
    for op,kinds in [('create',['rootbit','pinocchio']),('authority',['rootbit','native','pinocchio']),('mint_one',['rootbit']),('issue',['rootbit','native','pinocchio','anchor']),('transfer',['rootbit','native','pinocchio','anchor'])]:
        for k in kinds:
            blob=root if k=='rootbit' else ref('token-metadata' if op=='authority' else 'transfer-tokens',k)
            cases=['success','unsigned']
            if op=='create':cases+=['occupied']+(['rollback'] if k=='rootbit' else [])
            if op in ('authority','mint_one'):cases+=['wrong_pda']
            if op in ('issue','mint_one'):cases+=['wrong_authority']
            if op in ('transfer','issue'):cases+=['zero','cold','idempotent']
            if op=='transfer':cases+=['overdraw']
            for case in cases:
                r=trial(k,op,case,blob)
                rows.append(r)
                if case in ('success','cold','idempotent') or not r['match']:print(op,k,case,r['cu'],r['match'],r['error'],len(r['diffs']))
    Path('spl-results.json').write_text(json.dumps(rows,indent=2))
    if not all(r['match'] for r in rows):raise ValueError('unexpected token effects')
if __name__=='__main__':main()
