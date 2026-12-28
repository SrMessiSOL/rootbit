"""Compare observable log output using the ABI of each upstream implementation."""
from toggle import image,disc
from solders.litesvm import LiteSVM
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.instruction import Instruction, AccountMeta
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from pathlib import Path
import json,hashlib

def simulate(pid,blob,args,include_payer=False):
    vm=LiteSVM()
    vm.add_program(pid,blob)
    payer=Keypair.from_seed(bytes([91])*32)
    vm.airdrop(payer.pubkey(),100000000)
    tx=Transaction.new_signed_with_payer([Instruction(pid,args,[AccountMeta(payer.pubkey(),True,True)] if include_payer else [])],payer.pubkey(),[payer],vm.latest_blockhash())
    res=vm.send_transaction(tx)
    failed=isinstance(res,FailedTransactionMetadata)
    meta=res.meta() if failed else res
    return dict(cu=meta.compute_units_consumed(),error=str(res.err()) if failed else None,
                logs=meta.logs(),bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest())

def cases():
    for k in ('rootbit','anchor','pinocchio','native'):
        pid=Pubkey.from_string('2phbC62wekpw95XuBk4i1KX4uA8zBUWmYbiTMhicSuBV')
        args=disc('global:hello') if k=='anchor' else b''
        r=simulate(pid,image(k,'hello-solana','greeting'),args)
        messages=[s[13:] for s in r['logs'] if s.startswith('Program log: ') and not (k=='anchor' and s.startswith('Program log: Instruction: '))]
        ok=not r['error'] and messages[0]=='Hello, Solana!' and (str(pid) in messages[1] or str(list(bytes(pid))) in messages[1])
        yield dict(framework=k,operation='hello',case='hello',match=ok,**r)
        pid=Pubkey.from_string('DgoL5J44aspizyUs9fcnpGEUJjWTLJRCfx8eYtUMYczf')
        blob=image(k,'processing-instructions','park')
        for case,height in [('low',0),('threshold',5),('pass',6),('max',2**32-1),('invalid_utf8',6),('short',6)]:
            name=b'Explorer' if height>5 else b'Rootbit!'
            if case=='invalid_utf8':name=bytes([255])*8
            args=(disc('global:go_to_park') if k=='anchor' else b'')+((8).to_bytes(4,'little') if k in ('anchor','native') else b'')+name+height.to_bytes(4,'little')
            r=simulate(pid,blob,args[:-1] if case=='short' else args)
            if case in ('short','invalid_utf8'):
                ok=r['error'] is not None
            else:
                verdict='You are tall enough to ride this ride. Congratulations.' if height>5 else 'You are NOT tall enough to ride this ride. Sorry mate.'
                want=['Welcome to the park, '+name.decode()+'!',verdict]
                ok=not r['error'] and [s[13:] for s in r['logs'] if s.startswith('Program log: ') and not (k=='anchor' and s.startswith('Program log: Instruction: '))]==want
            yield dict(framework=k,operation='park',case=case,match=ok,**r)

if __name__=='__main__':
    rows=list(cases())
    Path('logging-results.json').write_text(json.dumps(rows,indent=2))
    for r in rows:
        if not r['match'] or r['case'] in ('pass','hello'):print(r['framework'],r['case'],r['cu'],r['match'],r['logs'][1:3] if not r['match'] else '')
    if not all(x['match'] for x in rows):raise ValueError('unexpected logs')
