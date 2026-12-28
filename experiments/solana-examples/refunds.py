from spl_cases import *
from rb.dispatch import bundle
PID=Pubkey.from_string('3o3jk7aj2aGCGsbChkgeNdHcBmeEmGA7BtpnTXdVSgtr')
def program():
    return bundle([(i,Path('tokens',n+'.root').read_text()) for i,n in enumerate(['refund','close_vault','retire_offer'])],decode_first=True,register_alloc=True,typed_ranges=True,compact_math=True)
def chained_refund():
    return bundle([(i,Path('tokens',n+'.root').read_text()) for i,n in [(0,'refund_close'),(2,'retire_offer')]],decode_first=True,register_alloc=True,typed_ranges=True,compact_math=True)
def trial_refund(k,case,blob):
    vm=LiteSVM()
    vm.add_program(PID,blob)
    fee,user=[Keypair.from_seed(bytes([i])*32) for i in (63,64)]
    maker=user.pubkey()
    vm.airdrop(fee.pubkey(),1000000000)
    vm.airdrop(maker,3000000)
    mint=Pubkey.from_bytes(bytes([44])*32)
    other=Pubkey.from_bytes(bytes([42])*32)
    order=u(101)
    offer,bump=Pubkey.find_program_address([b'offer',bytes(maker),order],PID)
    vault,dest=ata(offer,mint),ata(maker,mint)
    if case=='wrong_destination':dest=ata(other,mint)
    amount=0 if case=='empty' else 999
    data=(disc('account:Offer') if k=='anchor' else b'')+order+bytes(maker)+bytes(mint)+bytes(other)+u(250)+bytes([bump])
    def set_data(key,owner,buf):
        vm.set_account(key,Account(vm.minimum_balance_for_rent_exemption(len(buf)),buf,owner))
    set_data(offer,PID,data)
    set_data(mint,SPL,mint_data(maker,amount+7,6))
    vault_bytes=token_data(mint,offer,amount)
    if case=='close_denied':vault_bytes=vault_bytes[:129]+u(1,4)+bytes(other)
    set_data(vault,SPL,vault_bytes)
    set_data(dest,SPL,token_data(mint,other if case=='wrong_destination' else maker,7))
    sign=case!='unsigned'
    actor=M(maker,sign,True)
    if k in ('rootbit','chained'):
        ix=[Instruction(PID,b'\0'+order+b'\6',[ro(offer),ro(mint),rw(dest),rw(vault),actor,ro(SPL)]),
            Instruction(PID,b'\1'+order,[ro(offer),rw(vault),actor,ro(SPL)]),
            Instruction(PID,b'\2'+(u(102) if case=='rollback' else order),[rw(offer),ro(vault),actor,ro(SPL)])]
        if k=='chained':ix.pop(1)
    elif k=='once':
        ix=[Instruction(PID,bytes(1)+order+bytes([6]),[rw(offer),ro(mint),rw(dest),rw(vault),actor,ro(SPL)])]
    elif k=='anchor':
        ix=[Instruction(PID,disc('global:refund_offer'),[actor,ro(mint),rw(dest),rw(offer),rw(vault),ro(SPL)])]
    else:
        ix=[Instruction(PID,b'\2',[rw(offer),ro(mint),rw(dest),rw(vault),actor,ro(SPL)]+([ro(SYSTEM)] if k=='native' else []))]
    keys=[maker,offer,vault,dest,mint]
    before=[vm.get_account(p) for p in keys]
    tx=Transaction.new_signed_with_payer(ix,fee.pubkey(),[fee,user] if sign else [fee],vm.latest_blockhash())
    res=vm.send_transaction(tx)
    fail=isinstance(res,FailedTransactionMetadata)
    meta=res.meta() if fail else res
    success=case in ('success','empty')
    expected=before
    if success:
        expected=[Account(sum(a.lamports for a in before[:3]),b'',SYSTEM),None,None,
                  Account(before[3].lamports,token_data(mint,maker,amount+7),SPL),before[4]]
    if case=='rollback':assert f'InstructionError(({len(ix)-1},' in str(res.err())
    if case=='close_denied':
        assert fail and f"InstructionError(({1 if k=='rootbit' else 0}," in str(res.err())
        spl_logs=[s for s in meta.logs() if s.startswith('Program '+str(SPL)+' ')]
        assert any(s.endswith(' success') for s in spl_logs) and ' failed:' in spl_logs[-1],spl_logs
    ok=fail!=success and expected==[vm.get_account(p) for p in keys]
    return dict(tx_bytes=len(bytes(tx)),instructions=len(ix),framework=k,operation='refund',case=case,match=ok,cu=meta.compute_units_consumed(),bytes=len(blob),
                error=str(res.err()) if fail else None,logs=meta.logs(),sha256=hashlib.sha256(blob).hexdigest())
if __name__=='__main__':
    rows=[]
    for k in ('rootbit','anchor','pinocchio','native'):
        blob=program() if k=='rootbit' else ref('escrow',k)
        for case in ['success','empty','unsigned','wrong_destination']+(['rollback'] if k=='rootbit' else []):
            r=trial_refund(k,case,blob)
            rows.append(r)
            if case=='success' or not r['match']:print(k,case,r['cu'],r['match'],r['error'],r['logs'][-3:] if not r['match'] else '')
    Path('refund-results.json').write_text(json.dumps(rows,indent=2))
    if not all(r['match'] for r in rows):raise ValueError('unexpected refund')
