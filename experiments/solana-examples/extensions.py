"""Offline Token-2022 mint lifecycle comparisons."""
from spl_cases import *
from rb.dispatch import bundle
from rb.language import SPL22
TOKEN=Pubkey.from_string(SPL22)
PID=Pubkey.from_string('2azoL1eEGd2yRM2Dxa6Rmt3JcHn4bDVokeRNFiHEGYEZ')
NAMES=['default_account_state','interest_bearing','mint_close_authority','multiple','non_transferable','permanent_delegate','transfer_fee']
ROUTES=[[0,6,7],[1,6,8],[2,6],[2,4,6],[4,6],[3,6],[5,6,9]]

def program():
    return bundle([(i,p.read_text()) for i,p in enumerate(sorted(Path('extensions').glob('*.root')))],
                  decode_first=True,register_alloc=True,typed_ranges=True,compact_math=True)

def expected(tag,payer,clock,decimals):
    key=bytes(payer)
    def tlv(kind,data=b''):return u(kind,2)+u(len(data),2)+data
    time=clock.unix_timestamp.to_bytes(8,'little',signed=True)
    schedule=lambda epoch,bps:u(epoch)+u(5*10**decimals)+u(bps,2)
    close=tlv(3,key)
    fixed=tlv(9)
    fields=[tlv(6,b'\1'),tlv(10,key+time+u(0,2)+time+u(100,2)),close,close+fixed,fixed,
        tlv(12,key),tlv(1,key*2+u(0)+schedule(clock.epoch,100)+schedule(clock.epoch+2,1000))]
    return mint_data(payer,0,decimals)+bytes(83)+b'\1'+fields[tag]

def chained_program(once=False):
    sources=[p.read_text() for p in sorted(Path('extensions').glob('*.root'))]
    routes=[] if once else [(10,sources[10])]
    for tag,ops in enumerate(ROUTES):
        fields=' role:pubkey' if tag in (2,3,5) else ' cap:u64' if tag==6 else ''
        head=sources[6].split('invoke(')[0].replace('program initialize','program mint_'+str(tag))
        head=head.replace('decimals:u8','decimals:u8'+fields).replace('tag == 6','tag == '+str(tag))
        calls=[line for op in ops for line in sources[op].splitlines() if line.startswith('invoke(')]
        if once:
            space=(171,222,202,206,170,202,278)[tag]
            head=head.replace('account payer signer','account payer signer mut').replace('require tag', 'callee system "11111111111111111111111111111111"\naccount rent rentvar\nrequire tag')
            head=head.replace('require mint.owner == token_program.key',f'require mint.lamports == 0\nlet funds:u64 = {128+space} * rent.per_byte')
            calls.insert(0,f'invoke(system,[write_sign(payer),write_sign(mint)],[u8(0),u8(0),u8(0),u8(0),u64(funds),u64({space}),pubkey(token_program.key)])')
        routes.append((tag,head+'\n'.join(calls+['accept',''])))
    return bundle(routes,decode_first=True,register_alloc=True,typed_ranges=True,compact_math=True)

def trial(tag,k,case,blob):
    vm=LiteSVM()
    vm.add_program(PID,blob)
    fee,user,new=[Keypair.from_seed(bytes([i])*32) for i in (40,41,42)]
    payer,mint=user.pubkey(),new.pubkey()
    vm.airdrop(fee.pubkey(),10**9)
    vm.airdrop(payer,10**8)
    if case=='occupied':vm.airdrop(mint,3000000)
    decimals=6 if case=='six' else 2
    data=expected(tag,payer,vm.get_clock(),decimals)
    rent=vm.minimum_balance_for_rent_exemption(len(data))
    before=[vm.get_account(x) for x in (payer,mint)]
    sign=case!='unsigned'
    fresh=M(mint,sign,True)
    actor=M(payer,True,True)
    token=ro(TOKEN)
    ix=[]
    def add(metas,args):ix.append(Instruction(PID,args,metas))
    if k=='once':
        extra=bytes(payer) if tag in (2,3,5) else u(5*10**decimals) if tag==6 else b''
        add([fresh,actor,token,ro(SYSTEM),ro(RENT)],bytes([tag,decimals])+extra)
    elif k=='chained':
        add([actor,fresh,ro(SYSTEM),token,ro(RENT)],bytes([10])+u(len(data)))
        extra=bytes(payer) if tag in (2,3,5) else u(5*10**decimals) if tag==6 else b''
        add([fresh,actor,token],b'' if case=='rollback' else bytes([tag,decimals])+extra)
    elif k=='rootbit':
        add([actor,fresh,ro(SYSTEM),token,ro(RENT)],bytes([10])+u(len(data)))
        for op in ROUTES[tag]:
            args={6:bytes([decimals]),5:u(5*10**decimals),9:u(5*10**decimals)}.get(op,b'')
            if op in (2,3):args=bytes(payer)
            add([fresh,actor,token],bytes([op])+args)
        if case=='rollback':ix[-1]=Instruction(PID,b'',ix[-1].accounts)
    elif k=='anchor':
        accounts=[actor,fresh,token,ro(SYSTEM)]
        add(accounts,disc('global:initialize_'+NAMES[tag])+(u(0,2) if tag==1 else b''))
        if tag==0:add(accounts,disc('global:update_default_state')+bytes([1]))
        if tag==1:add(accounts,disc('global:update_rate')+u(100,2))
    else:
        add([fresh,ro(payer)]+([ro(payer)] if tag in (2,3,5) else [])+[actor,ro(RENT),ro(SYSTEM),token],bytes([tag,decimals]))
    tx=Transaction.new_signed_with_payer(ix,fee.pubkey(),[fee,user]+([new] if sign else []),vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    meta=result.meta() if failed else result
    err=str(result.err()) if failed else None
    valid=case in ('success','six')
    wanted=[Account(10**8-rent,b'',SYSTEM),Account(rent,data,TOKEN)] if valid else before
    actual=[vm.get_account(x) for x in (payer,mint)]
    ok=failed!=valid and wanted==actual
    if case=='rollback':ok=ok and f'InstructionError(({len(ix)-1},' in str(err)
    if not ok:
        print(tag,k,case,err,meta.logs()[-3:],flush=True)
        if actual[1] and valid:print([(i,x,y) for i,(x,y) in enumerate(zip(data,actual[1].data)) if x!=y][:5])
    return dict(operation=NAMES[tag],framework=k,case=case,match=ok,cu=meta.compute_units_consumed(),error=err,
        bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest(),instructions=len(ix),tx_bytes=len(bytes(tx)),logs=meta.logs())

def run():
    rows=[]
    for k in ('rootbit','pinocchio','native','anchor'):
        blob=program() if k=='rootbit' else ref('token-2022/extensions',k)
        for tag in range(7):
            if k=='native' and tag in (1,5):continue
            if k=='anchor' and tag not in (0,1,4):continue
            for case in ['success','unsigned','occupied']+(['six'] if k!='anchor' else [])+(['rollback'] if k=='rootbit' else []):
                rows.append(trial(tag,k,case,blob))
    if not all(r['match'] for r in rows):raise ValueError('extension mismatch')
    Path('extension-results.json').write_text(json.dumps(rows,indent=2))
    print(len(rows),'passed')
if __name__=='__main__':run()
