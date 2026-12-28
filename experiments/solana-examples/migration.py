"""Exercise both unchanged reference verifiers through pinned Rootbit adapters."""
from more_cases import *
from catalog import base
import re

def run():
    rows=[]
    for side,addr in [('before','GFyDg3B1y68wFvER71iazSTmC64pEmGsuaih6H3B7yMf'),('after','9xNiVSD8WFUqbMjDcMLq7gFa4X1K9j5Cn9qsD2VY4ukP')]:
        path='cryptography/bn254-to-bls12-381'
        refid=Pubkey.from_string(addr)
        project=next(p for p in projects[path] if 'bls-multisig/'+side+'/' in p['manifest'])
        reference_blob=Path('artifacts',path,project['elf']).read_bytes()
        if side=='before':
            src=(base/path/'bls-multisig/before/pinocchio/tests/bls-multisig.test.ts').read_text(encoding='utf8')
            keys=re.findall("'([0-9a-f]{256})'",src.split('const pubkeys = [')[1].split('].map')[0])
            assert len(keys)==3
            def value(field):return re.search(field+r": hex\(\s*'([0-9a-f]+)'",src)[1]
            payload=bytes.fromhex(value('aggregateSignature')+value('negatedMessageHash')+''.join(keys))
        else:payload=bytes.fromhex(Path('artifacts/vector.hex').read_text(encoding='utf-8-sig'))
        assert len(payload)==(512 if side=='before' else 768)
        names=['part'+str(i) for i in range(len(payload)//32)]
        source='program adapter\nchecked integers\ninput '+' '.join(n+':pubkey' for n in names)+'\ncallee verifier "'+addr+'"\ninvoke(verifier,[],['+','.join('pubkey('+n+')' for n in names)+'])\naccept\n'
        candidate=Path('more',side+'.root')
        assert candidate.read_text()==source
        blob=image('rootbit','','more/'+side)
        for direct in (True,False):
            vm=LiteSVM()
            user=Keypair.from_seed(bytes([101])*32)
            vm.airdrop(user.pubkey(),10**9)
            vm.add_program(refid,reference_blob)
            adapter=Pubkey.from_bytes(bytes([47])*32)
            vm.add_program(adapter,blob)
            ix=Instruction(refid if direct else adapter,payload,[] if direct else [ro(refid)])
            tx=Transaction.new_signed_with_payer([ix],user.pubkey(),[user],vm.latest_blockhash())
            r=vm.send_transaction(tx)
            assert not isinstance(r,FailedTransactionMetadata),r.meta().logs()
            if not direct:
                inner,=r.inner_instructions()[0]
                assert bytes(inner.instruction().data)==payload
            rows.append(dict(side=side,direct=direct,cu=r.compute_units_consumed(),tx_bytes=len(bytes(tx)),logs=r.logs()))
    Path('migration-results.json').write_text(json.dumps(rows,indent=2))
if __name__=='__main__':run()
