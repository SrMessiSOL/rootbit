"""Isolated Z3 context per large selector. The parent checks the ELF digest."""
import json
import struct
import sys
from pathlib import Path

from differential35 import build
from rb import proof35,ir
from rb.language import Program
from rb.pairproof import certify


def run(op, compact_ratios=False):
    program=Program(ir.encode(Path('compare/full.root').read_text()))
    binary,targets=build(program,True,compact_ratios=compact_ratios)
    targets['pair']=certify(list(struct.iter_unpack('<BBhi',binary[120:])))
    return proof35.validate(program,binary,op,targets)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("op", type=int)
    parser.add_argument("--compact-ratios", action="store_true")
    args=parser.parse_args()
    print(json.dumps(run(args.op, args.compact_ratios)))
