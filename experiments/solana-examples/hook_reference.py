"""Reference execution through the real Token-2022 TransferChecked instruction."""
from extensions import *
PROGRAMS={'hello-world':'jY5DfVksJT8Le38LCaQhz5USeiGu4rUeVSS8QRAMoba','counter':'1qahDxKHeCLZhbBU2NyMU6vQCQmEUmdeSEBrG5drffK'}

PROGRAMS['account-data-as-seed']=PROGRAMS['counter']

PROGRAMS['transfer-switch']='FjcHckEgXcBhFmSGai3FRpDLiT6hbpV893n8iTxVd81g'

def transfer(name,amount,blob,k='anchor',enabled=True,direct=False):
    switch=name=='transfer-switch'
    seeded=name=='account-data-as-seed'
    vm=LiteSVM()
    pid=Pubkey.from_string(PROGRAMS[name])
    vm.add_program(pid,blob)
    user=Keypair.from_seed(bytes([46])*32)
    owner=user.pubkey()
    vm.airdrop(owner,10**9)
    mint,source,dest=[Pubkey.from_bytes(bytes([i])*32) for i in (47,48,49)]
    meta=Pubkey.find_program_address([b'extra-account-metas',bytes(mint)],pid)[0]
    counter=Pubkey.find_program_address([b'counter']+([bytes(owner)] if seeded else []),pid)[0]
    count=int(name!='hello-world')
    def acc(data,program=TOKEN):return Account(vm.minimum_balance_for_rent_exemption(len(data)),data,program)
    def token(n):return acc(token_data(mint,owner,n)+bytes([2,15,0,1,0,0]))
    entries=u(count,4)+count*(bytes([1,1,7])+b'counter'+(bytes([4,0,32,32])+bytes(19) if seeded else bytes(23))+bytes([0,1]))
    if switch:
        counter=Pubkey.find_program_address([bytes(owner)],pid)[0]
        entries=u(1,4)+bytes([1,3,3])+bytes(32)
    state={mint:acc(mint_data(owner,100,2)+bytes(83)+bytes([1,14,0,64,0])+bytes(owner)+bytes(pid)),
           source:token(100),dest:token(0),meta:acc(disc('spl-transfer-hook-interface:execute')+u(len(entries),4)+entries,pid)}
    if switch:state[counter]=acc(disc('account:TransferSwitch')+bytes(owner)+bytes([int(enabled)]),pid)
    elif count:state[counter]=acc(disc('account:CounterAccount')+u(7),pid)
    for p,a in state.items():vm.set_account(p,a)
    metas=[rw(source),ro(mint),rw(dest),M(owner,True,True),ro(pid),ro(meta)]+([ro(counter) if switch else rw(counter)] if count else [])
    ix=Instruction(TOKEN,bytes([12])+u(amount)+bytes([2]),metas)
    if direct:
        accounts=[ro(source),ro(mint),ro(dest),ro(owner),ro(meta)]+([ro(counter)] if count else [])
        ix=Instruction(pid,disc('spl-transfer-hook-interface:execute')+u(amount),accounts)
    tx=Transaction.new_signed_with_payer([ix],owner,[user],vm.latest_blockhash())
    result=vm.send_transaction(tx)
    if direct or (switch and not enabled):
        assert isinstance(result,FailedTransactionMetadata)
        logs=result.meta().logs()
        assert any(str(pid)+' failed:' in s for s in logs),logs
        assert all(vm.get_account(p)==a for p,a in state.items())
        return dict(operation=name,amount=amount,framework=k,tx_bytes=len(bytes(tx)),cu=result.meta().compute_units_consumed(),
                    bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),logs=logs,error=str(result.err()))
    if isinstance(result,FailedTransactionMetadata):raise ValueError(result.meta().logs()[-6:])
    logs=result.logs()
    assert any(str(pid)+' invoke' in s for s in logs)
    if switch:pass
    elif count and k=='rootbit':
        assert any(f'0x8, {int(amount>50):#x}, {amount:#x}, 0x0, 0x0' in s for s in logs),logs
    else:
        assert any(('8 times' if count else 'Hello Transfer Hook!') in s for s in logs)
        if count:assert any('amount is too big' in s for s in logs)==(amount>50)
    state[source]=token(100-amount)
    state[dest]=token(amount)
    assert all(vm.get_account(p)==a for p,a in state.items())
    return dict(operation=name,amount=amount,framework=k,tx_bytes=len(bytes(tx)),cu=result.compute_units_consumed(),
                bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),logs=logs)
if __name__=='__main__':
    rows=[]
    for name in ('hello-world','counter'):
        blob=ref('token-2022/transfer-hook/'+name,'anchor')
        for n in (1,50,51):
            rows.append(transfer(name,n,blob))
            print(name,n,rows[-1]['cu'])
    Path('hook-results.json').write_text(json.dumps(rows,indent=2))
