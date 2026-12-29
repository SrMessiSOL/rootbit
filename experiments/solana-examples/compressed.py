"""ABI-only comparisons: no downstream Bubblegum or compression state transition."""
from more_cases import *
from rb.sbpf import Assembler,elf

BG=Pubkey.from_string('BGUMAp9Gq7iTEuizy4pqaxsTyUCBK68MDfK752saRPUY')
COMP=Pubkey.from_string('cmtDvXumGCrqC1Age74AVPhSRVXJMd8PJS91L8KbNCK')
paths={'burn':('cnft-burn','C6qxH8n6mZxrrbtMtYWYSp8JR8vkQ55X1o4EBg7twnMv'),
       'withdraw_cnft':('cnft-vault','Fd4iwpPWaCU8BNwGQGtvvrcvG4Tfizq3RgLm8YLBJX6D'),
       'verify':('cutils','BuFyrgRYzg2nPhqYrxZ7d9uYUs4VXtxH71U8EcoAfTQZ')}

def capture(op,k,nonce,reject):
    project,address=paths[op]
    pid=Pubkey.from_string(address)
    root=k=='rootbit'
    vm=LiteSVM()
    blob=image(k,'','more/'+op) if root else reference('compression/'+project+'/anchor')
    vm.add_program(pid,blob)
    for target in (BG,COMP):
        obs=Assembler()
        obs.finish(77 if reject else 0)
        vm.add_program(target,elf(obs.link()[0]))
    user=Keypair.from_seed(bytes([17])*32)
    owner=user.pubkey()
    vm.airdrop(owner,10**9)
    tree,receiver,wrapper,a,b=[Pubkey.from_bytes(bytes([i])*32) for i in range(50,55)]
    authority=Pubkey.find_program_address([bytes(tree)],BG)[0]
    vault=Pubkey.find_program_address([b'cNFT-vault'],pid)[0]
    asset=Pubkey.find_program_address([b'asset',bytes(tree),u(nonce)],BG)[0]
    if op=='verify':
        metas=[M(owner,True,True),ro(receiver),ro(tree),ro(COMP)]+([ro(asset)] if root else [])
    else:
        metas=([M(owner,True,True),rw(authority)] if op=='burn' else [rw(authority),ro(vault),ro(receiver)])
        metas+=[rw(tree),ro(wrapper),ro(COMP),ro(BG),ro(SYSTEM)]
    metas.extend([ro(a),ro(b)])
    args=bytes(range(96))+u(nonce)+u(257,4)
    if not root:args=disc('global:'+('burn_cnft' if op=='burn' else op))+args
    ix=Instruction(pid,args,metas)
    tx=Transaction.new_signed_with_payer([ix],owner,[user],vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    meta=result.meta() if failed else result
    assert failed==reject,(op,k,meta.logs()[-5:])
    inner,=meta.inner_instructions()[0]
    call=inner.instruction()
    keys=tx.message.account_keys
    return [str(keys[call.program_id_index]),[str(keys[i]) for i in call.accounts],bytes(call.data).hex()]

if __name__=='__main__':
    rows=[]
    for op in paths:
        for nonce in (0,123456789):
            for reject in (False,True):
                a=capture(op,'anchor',nonce,reject)
                b=capture(op,'rootbit',nonce,reject)
                assert a==b,(op,a,b)
                rows.append(dict(operation=op,nonce=nonce,reject=reject,cpi=a))
    Path('compression-results.json').write_text(json.dumps(rows,indent=2))
    print(len(rows),'CPI traces matched')
