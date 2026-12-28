from more_cases import *

def run(k,case):
    vm=LiteSVM()
    pid=Pubkey.from_string('GUkjQmrLPFXXNK1bFLKt8XQi6g3TjxcHVspbjDoHvMG2')
    receiver=Pubkey.from_string('rec5EKMGg6MxZYaMdyBfgwp4d5rB9T1VQH5pJv5LtFJ')
    blob=image(k,'','more/price') if k=='rootbit' else reference('oracles/pyth/anchor')
    vm.add_program(pid,blob)
    wallet=Keypair.from_seed(bytes([80])*32)
    fee=wallet.pubkey()
    vm.airdrop(fee,10**9)
    account=Pubkey.from_bytes(bytes([52])*32)
    full=case!='partial'
    level=bytes([1]) if full else bytes([0,2])
    raw=disc('account:PriceUpdateV2')+bytes(fee)+level+bytes(range(32))+u(123456)+u(59)+u(2**32-8,4)+u(101)+u(99)+u(123455)+u(45)+u(30)
    raw=raw.ljust(134,bytes(1))
    if case=='short':raw=raw[:100]
    if case=='invalid':raw=bytes(8)+raw[8:]
    if case=='owner':receiver=SYSTEM
    before=Account(3000000,raw,receiver)
    vm.set_account(account,before)
    ix=Instruction(pid,b'' if k=='rootbit' else disc('global:read_price'),[ro(account)])
    tx=Transaction.new_signed_with_payer([ix],fee,[wallet],vm.latest_blockhash())
    r=vm.send_transaction(tx)
    failed=isinstance(r,FailedTransactionMetadata)
    logs=(r.meta() if failed else r).logs()
    assert failed==(case not in ('full','partial')) and vm.get_account(account)==before,(k,case,logs)
    if not failed:
        values=['0x1e240, 0x3b, 0xfffffff8, 0x65, '+hex(int(full))] if k=='rootbit' else ['Price: 123456','Confidence: 59','Exponent: -8','Publish Time: 101']
        assert all(v in ' '.join(logs) for v in values),logs
    return dict(framework=k,case=case,cu=(r.meta() if failed else r).compute_units_consumed(),logs=logs,
                bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),tx_bytes=len(bytes(tx)),error=str(r.err()) if failed else None)
if __name__=='__main__':
    rows=[run(k,c) for k in ('rootbit','anchor') for c in ('full','partial','short','owner','invalid')]
    Path('price-results.json').write_text(json.dumps(rows,indent=2))
    print(len(rows),'passed')
