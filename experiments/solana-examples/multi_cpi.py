"""Run all candidate and reference programs on independent VMs."""
from extensions import *
from refunds import program as split, chained_refund, trial_refund
from toggle import image
from hook_reference import PROGRAMS,transfer

def build(paths):
    routes=[(10,Path('extensions/10_allocate.root').read_text())]
    routes.extend((tag,Path('tokens',name+'.root').read_text()) for tag,name in paths)
    return bundle(routes,decode_first=True,register_alloc=True,typed_ranges=True,compact_math=True)

def setup(tag,k,case,blob):
    vm=LiteSVM()
    nft=tag==1
    pid=Pubkey.from_string('H31ofLpWqeAzF2Pg54HSPQGYifJad843tTJg8vCYVoh3') if nft else PID
    vm.add_program(pid,blob)
    fee,user,new=[Keypair.from_seed(bytes([i])*32) for i in (61,62,63)]
    payer=user.pubkey()
    mint=new.pubkey() if nft else Pubkey.from_bytes(bytes([99])*32)
    wallet=Pubkey.find_program_address([bytes(payer),bytes(TOKEN),bytes(mint)],ATA)[0] if nft else new.pubkey()
    vm.airdrop(fee.pubkey(),10**9)
    vm.airdrop(payer,10**8)
    def acc(d):return Account(vm.minimum_balance_for_rent_exemption(len(d)),d,TOKEN)
    if not nft:vm.set_account(mint,acc(mint_data(payer,0,6)))
    if case=='occupied':vm.airdrop(new.pubkey(),3000000)
    signer=case!='unsigned'
    actor=M(payer,True,True)
    fresh=M(new.pubkey(),signer,True)
    token=ro(TOKEN)
    name={7:'immutable_owner',8:'memo_transfer',1:'pointer'}[tag]
    ix=[]
    def add(metas,args):ix.append(Instruction(pid,args,metas))
    if k=='once':
        add([fresh,ro(mint),actor,token,ro(SYSTEM),ro(RENT)],bytes([tag]))
    elif k=='rootbit':
        size={1:234,7:170,8:171}[tag]
        add([actor,fresh,ro(SYSTEM),token,ro(RENT)],bytes([10])+u(size))
        if nft:
            auth=Pubkey.find_program_address([b'nft_authority'],pid)[0]
            add([fresh,ro(auth),token],bytes([1]))
            ix.append(Instruction(ATA,bytes([1]),[actor,rw(wallet),ro(payer),ro(mint),ro(SYSTEM),token]))
            add([rw(mint),rw(wallet),actor,ro(auth),token],bytes([2]))
            if case=='repeat':ix.append(ix[-1])
        else:add([fresh,ro(mint),actor,token],bytes([tag]))
    elif k=='anchor':
        add([actor,fresh,ro(mint),token,ro(SYSTEM)],disc('global:initialize_'+name))
    else:
        add([fresh,ro(mint)]+([ro(payer)] if tag==7 else [])+[actor,ro(SYSTEM),token],bytes([tag]))
    expected={p:vm.get_account(p) for p in (wallet,mint,payer)}
    if case=='success':
        if nft:
            # Token-2022 clears both the COption tag and authority bytes.
            expected[mint]=acc(bytes(36)+u(1)+bytes([0,1])+bytes(36+83)+bytes([1,18,0,64,0])+bytes(auth)+bytes(mint))
        tail=bytes([2,7,0,0,0]) if tag!=8 else bytes([2,8,0,1,0,1])
        expected[wallet]=acc(token_data(mint,payer,int(nft))+tail)
        cost=expected[wallet].lamports+(expected[mint].lamports if nft else 0)
        expected[payer]=Account(10**8-cost,b'',SYSTEM)
    tx=Transaction.new_signed_with_payer(ix,fee.pubkey(),[fee,user]+([new] if signer else []),vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    meta=result.meta() if failed else result
    actual={p:vm.get_account(p) for p in expected}
    ok=failed==(case!='success') and expected==actual
    if case=='repeat':ok=ok and 'InstructionError((4,' in str(result.err())
    if not ok:
        print(name,k,case,meta.logs()[-3:])
        for key,a in actual.items():
            if a and expected[key] and a!=expected[key]:print(len(a.data),a.lamports,[(i,b,c) for i,(b,c) in enumerate(zip(a.data,expected[key].data)) if b!=c][:6])
    return dict(operation=name,framework=k,case=case,match=ok,cu=meta.compute_units_consumed(),error=str(result.err()) if failed else None,
        bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),instructions=len(ix),tx_bytes=len(bytes(tx)),logs=meta.logs())

def block_transfer(k,case,blob,policy=False):
    pid=Pubkey.from_string('BLoCKLSG2qMQ9YxEyrrKKAQzthvW4Lu8Eyv74axF6mf')
    if policy:pid=Pubkey.from_string('3ku1ZEGvBEEfhaYsAzBZuecTPEa58ZRhoVqHVGpGxVGi')
    vm=LiteSVM()
    vm.add_program(pid,blob)
    user=Keypair.from_seed(bytes([46])*32)
    owner=user.pubkey()
    vm.airdrop(owner,10**9)
    mint,source,dest,receiver=[Pubkey.from_bytes(bytes([i])*32) for i in (47,48,49,50)]
    def pda(prefix,key):return Pubkey.find_program_address([prefix,bytes(key)],pid)[0]
    meta=pda(b'extra-account-metas',mint)
    prefix=b'ab_wallet' if policy else b'wallet_block'
    blocks=[pda(prefix,x) for x in (owner,receiver)]
    def acc(data,program=TOKEN):return Account(vm.minimum_balance_for_rent_exemption(len(data)),data,program)
    def token(w,n):return acc(token_data(mint,w,n)+bytes([2,7,0,0,0,15,0,1,0,0]))
    entries=u(2,4)+b''.join(bytes([1,1,len(prefix)])+prefix+bytes([4,i,32,32])+bytes(28-len(prefix)) for i in (0,2))
    state={mint:acc(mint_data(owner,100,2)+bytes(83)+bytes([1,14,0,64,0])+bytes(owner)+bytes(pid)),
           source:token(owner,100),dest:token(receiver,0),
           meta:acc(disc('spl-transfer-hook-interface:execute')+u(len(entries),4)+entries,pid)}
    if policy:
        mode=b'Allow' if case in ('allowed','unlisted') else b'Block'
        payload=bytes(owner)+bytes(mint)+bytes(12)+u(1,4)+u(2,4)+b'AB'+u(5,4)+mode
        state[mint]=acc(state[mint].data+u(19,2)+u(len(payload),2)+payload)
        if case=='allowed':state[blocks[1]]=acc(disc('account:ABWallet')+bytes(receiver)+bytes([1]),pid)
    for i,wallet in enumerate((owner,receiver)):
        if case==('blocked_sender','blocked_receiver')[i]:
            state[blocks[i]]=acc(disc('account:ABWallet')+bytes(wallet)+bytes(1) if policy else bytes([2])+bytes(wallet),pid)
    for p,a in state.items():vm.set_account(p,a)
    metas=[rw(source),ro(mint),rw(dest),M(owner,True,True),ro(pid),ro(meta),*map(ro,blocks)]
    ix=Instruction(TOKEN,bytes([12])+u(1)+bytes([2]),metas)
    tx=Transaction.new_signed_with_payer([ix],owner,[user],vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    logs=(result.meta() if failed else result).logs()
    assert any(str(pid)+' invoke' in s for s in logs),logs
    assert failed==(case not in ('success','allowed')),logs
    if not failed:
        state[source]=token(owner,99)
        state[dest]=token(receiver,1)
    else:assert any(str(pid)+' failed:' in s for s in logs)
    assert all(vm.get_account(p)==a for p,a in state.items())
    return dict(operation='allow-block-list' if policy else 'block-list',case=case,framework=k,tx_bytes=len(bytes(tx)),instructions=1,
                cu=(result.meta() if failed else result).compute_units_consumed(),match=True,
                bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),logs=logs,error=str(result.err()) if failed else None)

def cost_transfer(k,amount,blob):
    pid=Pubkey.from_string('FjcHckEgXcBhFmSGai3FRpDLiT6hbpV893n8iTxVd81g')
    vm=LiteSVM()
    vm.add_program(pid,blob)
    user=Keypair.from_seed(bytes([46])*32)
    owner=user.pubkey()
    vm.airdrop(owner,10**9)
    mint,source,dest,receiver=[Pubkey.from_bytes(bytes([i])*32) for i in (47,48,49,50)]
    wrapped=Pubkey.from_string('So11111111111111111111111111111111111111112')
    def pda(*args):return Pubkey.find_program_address(list(args),pid)[0]
    meta=pda(b'extra-account-metas',bytes(mint))
    delegate=pda(b'delegate')
    counter=pda(b'counter')
    payment,reserve=ata(owner,wrapped),ata(delegate,wrapped)
    def acc(data,program=TOKEN):return Account(vm.minimum_balance_for_rent_exemption(len(data)),data,program)
    def token(w,n):return acc(token_data(mint,w,n)+bytes([2,15,0,1,0,0]))
    def native(w,n,allowance=0):
        rent=vm.minimum_balance_for_rent_exemption(165)
        data=bytes(wrapped)+bytes(w)+u(n)+u(int(allowance>0),4)+(bytes(delegate) if w==owner else bytes(32))
        return Account(rent+n,data+bytes([1])+u(1,4)+u(rent)+u(allowance)+bytes(36),SPL)
    def entry(tag,data,write=True):return bytes([tag])+data.ljust(32,bytes(1))+bytes([0,int(write)])
    entries=u(7,4)+b''.join(entry(0,bytes(p),False) for p in (wrapped,SPL,ATA))
    entries+=entry(1,bytes([1,8])+b'delegate')
    entries+=b''.join(entry(135,bytes([3,i,3,6,3,5])) for i in (8,3))
    entries+=entry(1,bytes([1,7])+b'counter')
    state={mint:acc(mint_data(owner,100,2)+bytes(83)+bytes([1,14,0,64,0])+bytes(owner)+bytes(pid)),
           source:token(owner,100),dest:token(receiver,0),counter:acc(disc('account:CounterAccount')+bytes([7]),pid),
           meta:acc(disc('spl-transfer-hook-interface:execute')+u(len(entries),4)+entries,pid),
           wrapped:acc(bytes(44)+bytes([9,1])+bytes(36),SPL),
           payment:native(owner,100,60),reserve:native(delegate,0)}
    for p,a in state.items():vm.set_account(p,a)
    metas=[rw(source),ro(mint),rw(dest),M(owner,True,True),ro(pid),ro(meta),ro(wrapped),ro(SPL),ro(ATA),rw(delegate),rw(reserve),rw(payment),rw(counter)]
    ix=Instruction(TOKEN,bytes([12])+u(amount)+bytes([2]),metas)
    tx=Transaction.new_signed_with_payer([ix],owner,[user],vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    info=result.meta() if failed else result
    logs=info.logs()
    assert any(str(SPL)+' invoke' in s for s in logs),logs[-8:]
    assert failed==(amount>60),logs[-5:]
    if not failed:
        state[source]=token(owner,100-amount)
        state[dest]=token(receiver,amount)
        state[payment]=native(owner,100-amount,60-amount)
        state[reserve]=native(delegate,amount)
    assert all(vm.get_account(p)==a for p,a in state.items()),[(amount,p==payment,p==counter,[(i,x,y) for i,(x,y) in enumerate(zip(a.data,vm.get_account(p).data)) if x!=y][:4]) for p,a in state.items() if vm.get_account(p)!=a]
    return dict(operation='transfer-cost',case='success' if amount==1 else str(amount),framework=k,
                tx_bytes=len(bytes(tx)),instructions=1,cu=info.compute_units_consumed(),match=True,
                bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),logs=logs,error=str(result.err()) if failed else None)

def run():
    rows=[]
    for k in ('rootbit','pinocchio','chained'):
        blob={'rootbit':program,'pinocchio':lambda:ref('token-2022/extensions',k),'chained':chained_program}[k]()
        for tag in range(7):
            for case in ['success','six','occupied','unsigned']+([] if k=='pinocchio' else ['rollback']):
                rows.append(trial(tag,k,case,blob))
        blob={'rootbit':split,'pinocchio':lambda:ref('escrow',k),'chained':chained_refund}[k]()
        for case in ['success','empty','unsigned','wrong_destination','close_denied']+([] if k=='pinocchio' else ['rollback']):
            rows.append(trial_refund(k,case,blob))
    for k in ('rootbit','anchor','pinocchio'):
        blob=build([(7,'immutable_owner'),(8,'memo_transfer')]) if k=='rootbit' else ref('token-2022/extensions',k)
        for tag in (7,8):
            for case in ('success','occupied','unsigned'):rows.append(setup(tag,k,case,blob))
    blob=build([(1,'pointer'),(2,'single')])
    for case in ('success','occupied','unsigned','repeat'):rows.append(setup(1,'rootbit',case,blob))
    for name,op in zip(PROGRAMS,('hello','counter','seed','switch')):
        for k in ('rootbit','anchor'):
            blob=image(k,'','tokens/hook_'+op) if k=='rootbit' else ref('token-2022/transfer-hook/'+name,k)
            rows.append(dict(**transfer(name,1,blob,k,direct=True),match=True,case='direct',instructions=1))
            if op=='switch':
                rows.append(dict(**transfer(name,1,blob,k,False),match=True,case='disabled',instructions=1))
            for amount in (1,50,51):
                r=transfer(name,amount,blob,k)
                rows.append(dict(**r,match=True,case='success' if amount==1 else str(amount),instructions=1,error=None))
    for k in ('rootbit','pinocchio'):
        blob=image(k,'','tokens/hook_block') if k=='rootbit' else ref('token-2022/transfer-hook/block-list',k)
        for case in ('success','blocked_sender','blocked_receiver'):rows.append(block_transfer(k,case,blob))
    for k in ('rootbit','anchor'):
        blob=image(k,'','tokens/hook_cost') if k=='rootbit' else ref('token-2022/transfer-hook/transfer-cost',k)
        for n in (1,51,60,61):rows.append(cost_transfer(k,n,blob))
        blob=image(k,'','tokens/hook_policy') if k=='rootbit' else ref('token-2022/transfer-hook/allow-block-list-token',k)
        for case in ('success','allowed','unlisted','blocked_sender','blocked_receiver'):
            rows.append(block_transfer(k,case,blob,True))
    if not all(r['match'] for r in rows):raise ValueError('state mismatch')
    Path('cpi-results.json').write_text(json.dumps(rows,indent=2))
    print(len(rows),'passed')
    report(rows)

def report(rows):
    index={(r['operation'],r['framework'],r['case']):r for r in rows}
    assert len(index)==len(rows)==195 and all(r['match'] for r in rows)
    lines=['# Multi-CPI and Transfer Hook experiments','',
           f"{len(rows)} independent LiteSVM transactions, including {sum(bool(r['error']) for r in rows)} expected failures. This suite replays earlier cases. Do not add its size to earlier suite totals.",
           '', '## CU / signed transaction bytes','',
           'Each cell includes all top-level instructions and nested calls. A dash means unmeasured. Rootbit split and chained use different programs compiled by the same compiler. The compiler admits additional fixed-layout sequences. The examples opt in by grouping the calls explicitly.',
           '', '| Path | Rootbit split | Rootbit candidate | Pinocchio | Anchor |','|---|---:|---:|---:|---:|']
    for op in dict.fromkeys(r['operation'] for r in rows):
        split=op in NAMES or op=='refund'
        cells=[]
        for fw in (('rootbit','chained') if split else ('','rootbit'))+('pinocchio','anchor'):
            row=index.get((op,fw,'success'))
            cells.append(f"{row['cu']} / {row['tx_bytes']}" if row else '-')
        lines.append('| '+op+' | '+' | '.join(cells)+' |')
    lines.extend(['','## ELF bytes','',
        '| Path | Split | Candidate | Pinocchio |','|---|---:|---:|---:|'])
    for op,label in [(NAMES[0],'Seven mint routes'),('refund','Escrow refund')]:
        sizes=[str(index[op,k,'success']['bytes']) for k in ('rootbit','chained','pinocchio')]
        lines.append('| '+label+' | '+' | '.join(sizes)+' |')
    lines.extend(['','## Interpretation','',
        '* The seven mint paths compare full mint bytes, rent and owner at two and six decimals. Rootbit allocates then performs setup in two instructions total. Pinocchio uses one. Rootbit accepts an externally calculated fee cap and separate role keys. The reference computes the cap itself. The bundles expose different operations.',
        '* Refund groups TransferChecked and CloseAccount. Retiring the offer still requires a second instruction. The close_denied fixture verifies an actual successful SPL transfer followed by a failed close and complete rollback. The rollback fixture additionally fails the final offer instruction.',
        '* Immutable Owner and Memo Transfer cover account setup only. The NFT pointer fixture creates a zero-decimal mint, a self-referencing pointer and an ATA, mints one unit and revokes mint authority. Repeating issuance fails atomically. No metadata content, game or master edition is created. No reference timing is claimed.',
        '* Hooks use real Token-2022 transfers with preloaded metadata lists. Rootbit currently accepts specific TLV layouts, owner transfers and selected policy modes. The allow/block case uses a single AB metadata field with empty name, symbol and URI. Mixed thresholds and admin setup remain open. The block-list case uses both wallet records and ImmutableOwner. Rootbit checks additional PDAs.',
        '* Hello, counter, account-data seed and switch also reject direct calls outside a transfer. Both counter examples log 8 starting from 7 and leave the account unchanged, matching the pinned implementations. Rootbit emits numeric logs. Switch-off and blocked-wallet cases preserve pre-state.',
        '* Transfer cost uses a synthetic wrapped SOL account and a 60-unit delegated allowance. Tests cover 1, 51, 60 and 61 units, including rollback on insufficient allowance. The counter remains unchanged. No network or wallet is involved.',
        '* CU depends on chosen addresses, program logs and checks. The state fixtures do not establish full ABI equivalence. See cpi-results.json for per-case CU, signed bytes, instruction counts, ELF sizes, hashes, errors and logs.',
        '', '## Reproduce','',
        'Use the exact setup in README.md, including the pinned examples checkout and Cargo locks. Build the Tokens and Token-2022 reference projects first. Then run from this directory.','',
        '    python build.py tokens/token-2022/transfer-hook/',
        '    python multi_cpi.py'])
    Path('MULTI_CPI.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':
    if not __debug__:raise RuntimeError('Assertions required')
    run()
