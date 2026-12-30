"""Compile both Rootbit profiles reproducibly, with no peer-specific flags."""
from pathlib import Path
import argparse,json,hashlib
from rb import ir
from rb.compiler import Compiler,compile_program
from rb.language import Program
ROOT=Path(__file__).resolve().parent;E=ROOT/'evidence'
POLICY=dict(compact_math=True,register_alloc=True,typed_ranges=True,private_spills=True,
            word_proofs=True,path_bounds=True,bounded_ratios=True,compact_ratios=True,
            field_ranges=True,wide_ratio=True,scalar_cleanup=True)

def profile():
    """Share one explicit profile across both programs and the matrix."""
    if not __debug__:
        raise SystemExit('Evidence requires Python assertions. Run without -O.')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scalar-cleanup', action=argparse.BooleanOptionalAction,
                        default=POLICY['scalar_cleanup'],
                        help='Enable the scalar pass on both sides (default on for this experiment only).')
    parser.add_argument('--fixed-layout', action='store_true',
                        help='Fold proved fixed account offsets in both Rootbit images.')
    args=parser.parse_args()
    policy=dict(POLICY,scalar_cleanup=args.scalar_cleanup)
    if args.fixed_layout:
        policy['fixed_layout']=True
    return policy

def main():
    policy=profile()
    E.mkdir(exist_ok=True)
    builds={}
    for name in ('refund','move'):
        p=ROOT/'sources'/f'{name}.root'
        source=p.read_bytes()
        blob=ir.encode(source.decode('utf-8'))
        for on in (False,True):
            c=Compiler(Program(blob))
            for option,status in policy.items():setattr(c,option,status)
            c.relational_bounds=on
            raw,asm=c.build()
            if raw!=compile_program(blob,**policy,relational_bounds=on)[0]:
                raise ValueError(f'Non-reproducible public compiler output for {name}, proof={on}')
            dest=E/f'{p.stem}-rootbit-{"proof" if on else "baseline"}'
            builds[dest.name]=dict(source_sha256=hashlib.sha256(source).hexdigest(),
                                   elf_sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw),
                                   options=dict(policy,relational_bounds=on))
            dest.with_suffix('.so').write_bytes(raw)
            dest.with_suffix('.asm').write_text(asm)
            if on:
                assert c.relational_report and c.relational_report['proofs']
                dest.with_suffix('.json').write_text(json.dumps(c.relational_report,indent=2)+'\n')
            print(p.name,on,len(raw),hashlib.sha256(raw).hexdigest(),c.relational_report and len(c.relational_report['proofs']),flush=True)
    (E/'rootbit_profile.json').write_text(json.dumps(policy,indent=2)+'\n',encoding='utf-8')
    (E/'rootbit_builds.json').write_text(json.dumps(builds,indent=2)+'\n',encoding='utf-8')
if __name__=='__main__':main()
