from extensions import *
from toggle import image

def exercise(op,k,case,blob):
    guard=op=='guard'
    pid=Pubkey.from_string('6tU3MEowU6oxxeDZLSxEwzcEZsZrhBJsfUR6xECvShid' if guard else '6qNqxkRF791FXFeQwqYQLEzAbGiqDULC5SSHVsfRoG89')
    vm=LiteSVM()
    vm.add_program(pid,blob)
    fee,user=[Keypair.from_seed(bytes([i])*32) for i in (43,44)]
    sender=user.pubkey()
    mint,source=[Pubkey.from_bytes(bytes([i])*32) for i in (45,46)]
    dest=Pubkey.find_program_address([b'pda'],pid)[0]
    vm.airdrop(fee.pubkey(),10**9)
    vm.airdrop(sender,10**8)
    authority=fee.pubkey() if case=='wrong_authority' else sender
    def acc(data):return Account(vm.minimum_balance_for_rent_exemption(len(data)),data,TOKEN)
    def accounts(n):
        return {mint:acc(mint_data(authority,13+(0 if guard else n),6)),
                source:acc(token_data(mint,sender,10-(n if guard else 0))+bytes([2,11,0,1,0,int(case=='enabled')])),
                dest:acc(token_data(mint,dest,3+n))}
    for key,a in accounts(0).items():vm.set_account(key,a)
    signed=case!='unsigned'
    actor=M(sender,signed,True)
    token=ro(TOKEN)
    amount=0 if case=='zero' else 1 if guard else 42
    if guard:
        metas=[rw(source),ro(mint),rw(dest),actor,token]
        args=u(1) if k=='rootbit' else b''
        if k=='anchor':
            metas=[actor,rw(source),rw(dest),ro(mint),token,ro(SYSTEM)]
            args=disc('global:cpi_transfer')
    else:
        metas=[actor,rw(mint),rw(dest),token]
        args=(disc('global:mint_token') if k=='anchor' else b'')+u(amount)
    tx=Transaction.new_signed_with_payer([Instruction(pid,args,metas)],fee.pubkey(),[fee]+([user] if signed else []),vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    meta=result.meta() if failed else result
    valid=case in ('disabled','success','zero')
    expected=accounts(amount if valid else 0)
    ok=valid!=failed and expected=={x:vm.get_account(x) for x in expected} and vm.get_balance(sender)==10**8
    if case=='enabled':ok=ok and 'InstructionErrorCustom(42)' in str(result.err()) and any(str(TOKEN)+' failed:' in line for line in meta.logs())
    if not ok:print(op,k,case,meta.logs()[-4:])
    return dict(operation=op,framework=k,case=case,match=ok,cu=meta.compute_units_consumed(),error=str(result.err()) if failed else None,
        bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),instructions=1,tx_bytes=len(bytes(tx)),logs=meta.logs())

if __name__=='__main__':
    rows=[]
    for op,project,cases in [('guard','cpi-guard',['disabled','enabled','unsigned']),('issue_interface','basics',['success','zero','unsigned','wrong_authority'])]:
        for k in ['rootbit','anchor']+(['pinocchio'] if op=='guard' else []):
            blob=image(k,'','tokens/'+op) if k=='rootbit' else ref('token-2022/'+project,k)
            rows.extend(exercise(op,k,c,blob) for c in cases)
    if not all(r['match'] for r in rows):raise ValueError('interface mismatch')
    Path('interface-results.json').write_text(json.dumps(rows,indent=2))
    print(len(rows),'passed')
