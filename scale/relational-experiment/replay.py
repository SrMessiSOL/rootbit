"""Independent signed LiteSVM comparison on the exact same transaction bytes."""
from pathlib import Path
import gzip,json,struct,random,hashlib
from statistics import mean,median
from solders.account import Account
from solders.instruction import AccountMeta,Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import TransactionErrorInstructionError,InstructionErrorCustom
ROOT=Path(__file__).resolve().parent; E=ROOT/'evidence'
MAX=2**64-1
PROFILES=('rootbit-baseline','rootbit-proof','rust-checked','rust-proved','lean-checked','lean-proved')
SYS=Pubkey.default()
def pack(*words):return struct.pack('<'+'Q'*len(words),*words)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def stats(vals):
    vals=sorted(vals)
    return dict(count=len(vals),mean=mean(vals) if vals else None,median=median(vals) if vals else None,
                p95=vals[(95*len(vals)+99)//100-1] if vals else None,max=max(vals) if vals else None)

def gen(name):
    rng=random.Random(972602 if name=='refund' else 972603)
    cases=[]
    def add(a,b,c,d=0,variant='normal'):
        cases.append(dict(id=len(cases),a=a,b=b,c=c,d=d,variant=variant))
    # Full cube over edge values for independent branch and overflow coverage.
    for a in (0,1,2,MAX//2,MAX-1,MAX):
        for b in (0,1,2,MAX//2,MAX-1,MAX):
            for c in (0,1,2,MAX//2,MAX-1,MAX):
                if name=='refund':add(a,b,c)
                else:
                    for d in (0,a,MAX):add(a,b,c,d)
    for _ in range(512):
        if name=='refund':
            a=rng.randrange(MAX+1);b=rng.randrange(a+1);c=rng.randrange(b+1)
            add(a,b,c)
            add(rng.randrange(MAX+1),rng.randrange(MAX+1),rng.randrange(MAX+1))
        else:
            cap=rng.randrange(MAX+1);a=rng.randrange(cap+1);b=rng.randrange(cap-a+1);c=rng.randrange(a+1)
            add(a,b,c,cap)
            add(*(rng.randrange(MAX+1) for _ in range(4)))
    for v in ('unsigned','readonly','foreign','wrong_data_size','short_ix','long_ix','too_few','extra_account'):
        if name=='refund':add(10,5,3,0,v)
        else:add(7,3,5,10,v)
    if name=='move':
        for v in ('duplicate','dest_readonly','dest_foreign','dest_wrong_data_size'):
            add(7,3,5,10,v)
    return cases

def expected(name,r):
    v=r['variant']
    special={'unsigned':3,'readonly':4,'foreign':9,'wrong_data_size':6,'short_ix':8,'long_ix':8,
             'too_few':1,'extra_account':1,'duplicate':2,'dest_readonly':4,'dest_foreign':9,'dest_wrong_data_size':6}
    if v in special:return special[v],None
    a,b,c,d=[r[k] for k in 'abcd']
    if name=='refund':
        if b>a:return 200,None
        if c>b:return 201,None
        x=a-b+c;y=b-c;assert 0<=x<=MAX and 0<=y<=MAX and x+y==a
        return 0,[x,y]
    if a>d:return 200,None
    if b>d-a:return 201,None
    if c>a:return 202,None
    x=a-c;y=b+c;assert 0<=x<=MAX and 0<=y<=MAX and x+y==a+b
    return 0,[x,y]

def replay(name,raw,cases,profile):
    payer=Keypair.from_seed(bytes([81])*32);signer=Keypair.from_seed(bytes([82])*32)
    pid=Pubkey.from_bytes(bytes([83])*32);dst=Pubkey.from_bytes(bytes([84])*32);extra=Pubkey.from_bytes(bytes([85])*32)
    vm=LiteSVM().with_transaction_history(0);vm.add_program(pid,raw);bh=vm.latest_blockhash()
    pf=Account(10**12,b'',SYS)
    rows=[]
    for r in cases:
        a,b,c,d=[r[k] for k in 'abcd'];v=r['variant']
        expected_code,post=expected(name,r)
        srcbytes=pack(17,19) if name=='refund' else pack(a)
        if v=='wrong_data_size':srcbytes+=pack(1)
        dstbytes=pack(b)+(pack(1) if v=='dest_wrong_data_size' else b'')
        src=Account(10**8,srcbytes,SYS if v=='foreign' else pid)
        dest=Account(10**8,dstbytes,SYS if v=='dest_foreign' else pid)
        extra_before=Account(10**8,b'',SYS)
        vm.set_account(signer.pubkey(),src);vm.set_account(dst,dest);vm.set_account(extra,extra_before);vm.set_account(payer.pubkey(),pf)
        signed=v!='unsigned' and not (v=='too_few' and name=='refund')
        metas=[AccountMeta(signer.pubkey(),signed,v!='readonly')]
        if name=='move':
            metas.append(AccountMeta(signer.pubkey() if v=='duplicate' else dst,False,v!='dest_readonly'))
        if v=='too_few':metas=metas[:-1]
        if v=='extra_account':metas.append(AccountMeta(extra,False,False))
        data=pack(a,b,c) if name=='refund' else pack(c,d)
        if v=='short_ix':data=data[:-8]
        if v=='long_ix':data+=pack(0)
        tx=Transaction.new_signed_with_payer([Instruction(pid,data,metas)],payer.pubkey(),[payer,signer] if signed else [payer],bh)
        result=vm.send_transaction(tx);failed=isinstance(result,FailedTransactionMetadata)
        meta=result.meta() if failed else result
        actual=0; error_index=None
        if failed:
            err=result.err()
            if isinstance(err,TransactionErrorInstructionError):
                error_index=err.index
            actual=err.err.code if isinstance(err,TransactionErrorInstructionError) and isinstance(err.err,InstructionErrorCustom) else str(err)
        src_actual=vm.get_account(signer.pubkey());dst_actual=vm.get_account(dst)
        src_expected=(Account(src.lamports,pack(*post) if name=='refund' else pack(post[0]),pid) if post is not None else src)
        dst_expected=(Account(dest.lamports,pack(post[1]),pid) if post is not None and name=='move' else dest)
        expected_fee=10000 if signed else 5000
        cpis=sum(len(inner) for inner in meta.inner_instructions())
        state_matches=(src_actual==src_expected and dst_actual==dst_expected and vm.get_account(extra)==extra_before)
        payer_matches=vm.get_account(payer.pubkey())==Account(pf.lamports-expected_fee,b'',SYS)
        ok=(failed==(expected_code!=0) and error_index==(0 if expected_code else None)
            and actual==expected_code and state_matches and payer_matches and meta.fee()==expected_fee
            and not cpis and not meta.return_data().data)
        rows.append(dict(id=r['id'],variant=v,expected=expected_code,actual=actual,match=ok,
                         failed=failed,error_index=error_index,cpis=cpis,state_matches=state_matches,
                         payer_matches=payer_matches,return_bytes=len(meta.return_data().data),
                         cu=meta.compute_units_consumed(),fee=meta.fee(),tx_sha256=sha(bytes(tx)),
                         source=bytes(src_actual.data).hex(),destination=bytes(dst_actual.data).hex()))
    return rows

def main():
    if not __debug__:
        raise SystemExit('Evidence requires Python assertions. Run without -O.')
    reports={};logs={}
    builds=json.loads((E/'rootbit_builds.json').read_text(encoding='utf-8'))
    policy=json.loads((E/'rootbit_profile.json').read_text(encoding='utf-8'))
    for name in ('refund','move'):
        cases=gen(name);reports[name]={};logs[name]={'cases':cases,'receipts':{}}
        if len(cases)!={'refund':1248,'move':1684}[name]:
            raise ValueError(f'Incomplete corpus for {name}')
        base=None
        for profile in PROFILES:
            raw=(E/f'{name}-{profile}.so').read_bytes()
            if profile.startswith('rootbit-'):
                build=builds[f'{name}-{profile}']
                if (build['elf_sha256']!=sha(raw) or
                        build['source_sha256']!=sha((ROOT/'sources'/f'{name}.root').read_bytes()) or
                        build['options']!=dict(policy,relational_bounds=profile=='rootbit-proof')):
                    raise ValueError(f'Build mismatch for {name}-{profile}. Rerun build_rootbit.py.')
            rows=replay(name,raw,cases,profile)
            if base is None:base=rows
            assert [r['tx_sha256'] for r in rows]==[r['tx_sha256'] for r in base]
            good=[r for r in rows if r['match']]
            mismatch=[(r['id'],r['variant'],r['expected'],r['actual']) for r in rows if not r['match']]
            paired=[r['cu']-b['cu'] for r,b in zip(rows,base) if r['match'] and b['match']]
            reports[name][profile]=dict(bytes=len(raw),elf_sha256=sha(raw),cases=len(rows),matches=len(good),mismatches=mismatch[:20],
                accepted=stats([r['cu'] for r in good if r['actual']==0]),
                rejected=stats([r['cu'] for r in good if r['actual']!=0]),
                pair=dict(less=sum(x<0 for x in paired),equal=paired.count(0),more=sum(x>0 for x in paired),
                          max_increase=max(paired,default=None),max_reduction=min(paired,default=None)))
            logs[name]['receipts'][profile]=rows
            print(name,profile,json.dumps(reports[name][profile],separators=(',',':')),flush=True)
    (E/'comparison.json').write_text(json.dumps(reports,indent=2)+'\n')
    with (E/'comparison_receipts.json.gz').open('wb') as dest:
        with gzip.GzipFile(filename='',mode='wb',fileobj=dest,mtime=0) as f:
            f.write(json.dumps(logs,separators=(',',':')).encode())
    if any(r['matches']!=r['cases'] for profiles in reports.values() for r in profiles.values()):
        raise SystemExit('Receipt mismatch. See evidence/comparison_receipts.json.gz.')
    if any(profiles['rootbit-proof']['pair']['more'] or
           profiles['rootbit-proof']['bytes']>profiles['rootbit-baseline']['bytes']
           for profiles in reports.values()):
        raise SystemExit('Rootbit compute or size regression. See evidence/comparison.json.')
if __name__=='__main__':main()
