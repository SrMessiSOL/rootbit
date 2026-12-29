"""Cross-program toggle. All signers and accounts exist only in local LiteSVM."""
from pathlib import Path
from hashlib import sha256
import json
from solders.account import Account
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.instruction import Instruction,AccountMeta as M
from solders.transaction import Transaction
from solders.litesvm import LiteSVM
from solders.transaction_metadata import FailedTransactionMetadata
from rb.compiler import compile_program
from rb.ir import encode
from catalog import projects

def disc(s):
    return sha256(s.encode()).digest()[:8]

def image(kind, project, name):
    if kind=='rootbit':
        return compile_program(encode(Path(name+'.root').read_text()),register_alloc=True,typed_ranges=True,compact_math=True)[0]
    folder='basics/'+project+'/'+kind
    items=projects[folder]
    item,=[x for x in items if len(items)==1 or x['elf'].endswith(name+'.so')]
    return Path('artifacts',folder,item['elf']).read_bytes()

def toggle(kind,route,case,images):
    vm=LiteSVM()
    hand,lever=map(Pubkey.from_string,['59c3ER1YrnnnezUVH7ix4WDUw9TQ9k7xH6wQyAmWvc52','A6GUsa5Ej8iWzMMP3B6otFVB5aaUckVm8a31Y5TMLYRV'])
    for program,blob in zip((hand,lever),images,strict=True):
        vm.add_program(program,blob)
    payer=Keypair.from_seed(bytes([98])*32)
    vm.airdrop(payer.pubkey(),1000000000)
    state=Pubkey.from_bytes(bytes([12])*32)
    initial=2 if case=='invalid_bool' else int(case=='turn_off')
    prefix=disc('account:PowerStatus') if kind=='anchor' else b''
    def account(value):
        return Account(3000000,prefix+bytes([value]),lever)
    vm.set_account(state,account(initial))
    name=b'Rootbit!' if case!='invalid_utf8' else bytes([255])*8
    args=(7 if case=='trailing_byte' else 9 if case=='truncated' else 8).to_bytes(4,'little')+name
    direct=route=='lever'
    if kind=='pinocchio':args=(bytes([1]) if direct else b'')+name
    if kind=='anchor':
        args=disc('global:'+('switch_power' if direct else 'pull_lever'))+args
    metas=[M(state,False,case!='readonly')]
    if not direct:metas.append(M(lever,False,False))
    ix=Instruction(lever if direct else hand,args,metas)
    tx=Transaction.new_signed_with_payer([ix],payer.pubkey(),[payer],vm.latest_blockhash())
    result=vm.send_transaction(tx)
    fail=isinstance(result,FailedTransactionMetadata)
    meta=result.meta() if fail else result
    success=case in ('turn_on','turn_off') or (case=='trailing_byte' and kind=='anchor') or (case=='invalid_bool' and kind=='pinocchio')
    entered=any(str(lever)+' invoke [2]' in x for x in meta.logs())
    ok=fail!=success and vm.get_account(state)==account(int(not initial) if success else initial) and (not success or direct or entered)
    return dict(framework=kind,operation=route,case=case,match=ok,cu=meta.compute_units_consumed(),
                error=str(result.err()) if fail else None,logs=meta.logs(),
                elf=[dict(bytes=len(b),sha256=sha256(b).hexdigest()) for b in images])

if __name__=='__main__':
    rows=[]
    for kind in ('rootbit','anchor','native','pinocchio'):
        images=[image(kind,'cross-program-invocation',name) for name in ('hand','lever')]
        for route in ('hand','lever'):
            for case in ('turn_on','turn_off','invalid_bool','trailing_byte','truncated','readonly','invalid_utf8'):
                if kind=='pinocchio' and case in ('trailing_byte','truncated'):continue
                row=toggle(kind,route,case,images)
                rows.append(row)
                if case=='turn_on' or not row['match']:print(kind,route,case,row['cu'],row['match'],row['error'])
    Path('toggle-results.json').write_text(json.dumps(rows,indent=2))
    if not all(r['match'] for r in rows):raise ValueError('unexpected result')
