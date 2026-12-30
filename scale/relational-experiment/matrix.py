"""Replay 49 existing Rootbit workloads with and without relational proofs."""
import json
from build_rootbit import E, profile
from rb import ir
from rb.compiler import compile_program
from scale.matrix.comparison import ROOT
from scale.matrix.run import inputs,measure_pair
def main():
    policy=profile()
    E.mkdir(exist_ok=True)
    saved=E/'rootbit_profile.json'
    if saved.exists() and json.loads(saved.read_text(encoding='utf-8')) != policy:
        raise SystemExit('Profile mismatch. Rerun build_rootbit.py with the same scalar setting.')
    rows=[]
    for p in inputs(set(range(1,50))):
        try:
            source=(ROOT/p.path).read_bytes();blob=ir.encode(source.decode())
            ims=[compile_program(blob,**policy,relational_bounds=flag)[0] for flag in (False,True)]
            for flag,raw in zip((False,True),ims):
                if raw!=compile_program(blob,**policy,relational_bounds=flag)[0]:
                    raise ValueError(f'Non-reproducible ELF, proof={flag}')
            r=measure_pair(p,source,ims,{})
            if {case['success'] for case in r['cases']} != {False,True}:
                raise ValueError('Both accepted and rejected cases are required')
            if any(case['fee']!=10000 for case in r['cases']):
                raise ValueError('Unexpected fee for two signatures')
            ds=[c['test_cu']-c['base_cu'] for c in r['cases']]
            r.update(cheaper=sum(x<0 for x in ds),equal=ds.count(0),slower=sum(x>0 for x in ds),max_increase=max([0]+ds))
            print(p.number,p.name,len(ims[0]),len(ims[1]),r['cheaper'],r['equal'],r['slower'],flush=True)
        except Exception as e:
            r=dict(number=p.number,name=p.name,error=repr(e))
            print('FAIL',r,flush=True)
        rows.append(r)
    good=[r for r in rows if 'error' not in r]
    summary=dict(workloads=len(rows),passed=len(good),errors=[r for r in rows if 'error' in r],
                 cases=sum(len(r['cases']) for r in good),
                 cheaper=sum(r['cheaper'] for r in good),equal=sum(r['equal'] for r in good),slower=sum(r['slower'] for r in good),
                 smaller=sum(r['test_bytes']<r['base_bytes'] for r in good),larger=sum(r['test_bytes']>r['base_bytes'] for r in good))
    (E/'matrix.json').write_text(json.dumps(dict(summary=summary,profiles=policy,workloads=rows),indent=2)+'\n',encoding='utf-8')
    print(summary,flush=True)
    if (summary['errors'] or summary['cases']!=278 or
            sorted(r['number'] for r in good)!=list(range(1,50))):
        raise SystemExit('Incomplete matrix or outcome mismatch. See evidence/matrix.json.')
    if summary['slower'] or summary['larger']:
        raise SystemExit('Regression in compute or size. See evidence/matrix.json.')
if __name__=='__main__':main()
