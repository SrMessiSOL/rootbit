"""Check selected arms in the compact wide ELF and independent arithmetic blocks."""
import json
import struct
from pathlib import Path
from verify_finance import Compiler, Program, ir
from proof28 import paired_rules
from rb import branches, helperproof, refinement
from rb.pairproof import certify
from rb.blockproof import prove as blocks


if __name__=='__main__':
    blob=ir.encode(Path('compare/full.root').read_text())
    p=Program(blob)
    c=Compiler(p)
    c.fused=c.compact_wide=c.precision=c.tuned=c.global_alloc=c.adaptive=c.paired=c.live_alloc=c.compact_errors=True
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--arms',type=int,nargs='+',choices=range(1,15),default=None)
    parser.add_argument('--range-opt', action='store_true')
    parser.add_argument('--compact-ratios', action='store_true')
    args=parser.parse_args()
    if args.compact_ratios and not args.range_opt:
        parser.error('--compact-ratios requires --range-opt')
    c.compact_ratios=args.compact_ratios
    if args.arms is None:
        args.arms=range(1,15) if args.range_opt else [1,2,5,6,9,10,11,12,13,14]
    c.range_opt=args.range_opt
    binary=c.build()[0]
    targets={c.labels[k]:k for k in ('power','ratio')}
    helpers=helperproof.prove(binary,c.labels['ratio'],c.labels['power'])
    targets["preserves_base"]=True
    targets['pair']=certify(list(struct.iter_unpack('<BBhi',binary[120:])))
    rules=paired_rules()
    outputs=[branches.validate(p,binary,operation=i,targets=targets,outputs_only=True)
             for i in range(1,15)]
    arms=[]
    for op in sorted(set(args.arms)):
        if op in (3,4,7,8) and args.range_opt:
            import subprocess,sys
            result=json.loads(subprocess.check_output(
                [sys.executable,'compare/select35.py',str(op)] +
                (['--compact-ratios'] if args.compact_ratios else []),timeout=600))
            if result['operation']!=op:raise ValueError('unexpected selector')
        else:
            result=branches.validate(p,binary,operation=op,targets=targets,incremental=True,intervals=op in (12,13),signed_factors=op in (12,13),guarded_math=op==13,split_zero='d' if op==9 else None)
        if result['status']!='proved' or result['elf_sha256']!=helpers['elf_sha256']:
            raise ValueError('incomplete proof')
        del result['solver_queries']
        arms.append(result)
    print(json.dumps(dict(output_checks=outputs,block_lemmas=blocks(),arms=arms,helpers=helpers,arithmetic=refinement.arithmetic(),
        claim_arithmetic=rules,scope='Single owned account ABI, listed selectors only, paired cut rules and local call semantics.'),indent=2,sort_keys=True))
