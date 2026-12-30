# Fixed account offsets

## Expected behavior

An entry such as `left.balance = left.balance - amount` keeps its source
syntax, checked arithmetic and observable outcome. Reading a later account
or the instruction payload requires all the same successful checks on the
preceding records as before. Rejection must report the same first error and
instruction index. No write, fee, call, account or rollback behavior changes.

The checked loader already advances through a fixed ordinary account by
10,336 bytes plus its size rounded up to a multiple of eight, once its size
and duplicate marker have passed. It still copies those addresses into
registers and spills the input pointer. A signed 16-bit load or store can
refer directly to the original input buffer when its exact displacement
is known at that instruction. No check is redundant merely because a
source declaration describes a fixed record.

## Scope

The experimental `fixed_layout=True` switch for `compile_program` requires
optimized checked integers and typed ranges. The default stays off. Accept
only standalone, fixed, ordinary accounts and forward edges with identical
pointer facts at every join. Leave the entire program unchanged
if any address, effect, frame overlap, control flow or displacement is
unsupported. No change to bundles, public ABI or release defaults.

## Why the rewrite preserves addresses

After register allocation, maintain an integer displacement for every
known input pointer in a register or aligned eight-byte private stack slot.
At entry, only r1 has displacement zero. On the original successful path a
tracked location holds the original input address plus this displacement.
In the new code r1 never moves. Pointer copies, private spills, reloads and
constant additions update the map, with no need to emit the instruction.
Scalar writes overwrite old facts. Every other memory operation must name
an exact tracked base, or an aligned private stack slot. The transformed
address is r1 plus the proven displacement and the original offset, and the
width and position stay the same. No account value is cached across writes.

The first trial accepted only error exits and missed ordinary checked
comparisons. Forward branches now require identical pointer maps at the
join, including the conservative fallthrough of unconditional jumps. The
pass changes nothing if a call, loop, unknown opcode, escaped pointer,
indirect frame access, overlapping partial access, unsupported write region
or displacement beyond 32,767 bytes makes this argument inconclusive.
This reasoning assumes the aligned loader ABI, separate stack and input
regions, and the assembler's literal return blocks. It is not an independent
proof of arbitrary ELF binaries.

## Reproduce

Development comparison based on `6167fde2b7ed0e6f98ee5539443c8be95abd6460`
with this isolated change. Python 3.13.9, solders 0.29.0 and z3-solver
4.13.4.0. Run in a clean checkout of the candidate.

~~~sh
python -B -m unittest discover -s tests -p test_fixed_layout.py -v
python -B -m scale.matrix.fixed_layout --out layout.json
python -B rootbit.py scale/matrix/simple/counter.root --optimize-checked --fixed-layout -o counter.so
~~~

Both matrix profiles use compact math, typed ranges, registers and word
proofs. Only the candidate enables fixed layout. The existing 49 local
models returned 152 cheaper and 126 equal signed cases, none slower.
28 binaries shrank, 21 stayed unchanged. The JSON records the individual
sources, ELF hashes, transaction and state digests, errors, fees and costs.
The separate CLI counter ELF is 504 bytes, SHA-256
`f882e57f62a179d6127afc4a19673216a9e1d28b769b0d3eece4f547d7842bf1`.

Two additional fixtures compare real signed LiteSVM receipts with explicit
expected outcomes. In 13 two-account movement cases the ELF went from 728
to 656 bytes and successful calls from 60 to 51 CU. In nine sensor cases
with an unaligned nine-byte state it went from 800 to 744 bytes and
57–59 to 50–52 CU. Cases include duplicate accounts combined with malformed
payloads, permissions, owner, arithmetic failure after a write and rollback
after a prior successful instruction. An intentionally wrong sensor write
must fail against the oracle for both profiles. These are local development
results and exclude dynamic layouts, CPI, unrelated compilers and mainnet.

## Reproduce the interaction with the other two passes

Use the authorized workflow checkout, based on signed arithmetic revision
`a46be7250aa4f47db8d7f3a7c46d77f0d106e132`. The ordinary matrix above
isolates this pass. The first command below enables scalar cleanup and
relational bounds on both sides. The second compares all three switches off
against all three on, preserving all other compiler options. Use the
reported profiles to interpret each result. Do not add the improvements
across reports.

~~~sh
python -B -m scale.matrix.fixed_layout --combined --out incremental.json
python -B -m scale.matrix.fixed_layout --all-passes --out all.json
~~~

The previous Windows attempt at the direct three-pass replay ended during
Z3 context allocation. Treat the 245 cheaper and 33 equal cases reconstructed
from separate reports as provisional until the direct replay succeeds.
Source hashes, ELF hashes, transaction hashes, fees, outcomes, account
digests and per-case CU are in each report. Only the independent review and
CI for the specific revision count toward integration.

The peer builder also accepts `--fixed-layout`. With the same checked
policy and scalar cleanup, the arithmetic pass must still remove exactly
the three independently reconstructed instructions on each sample. The
ELF checker verifies the two restricted successful transitions and guard
deletions. It does not prove all address rewrites on arbitrary programs.
The expected final ELF SHA-256 values from the earlier experiment are
`3e3990580a74840268a2db4a238122b544546c26e0be8db2125c3527cb317b16`
for refund and
`999b8df360f8c24084cad82869681571e42e9c032dfc6c1c2b4baf6bcf4eea31`
for move. The original `check_expected.py` pins only the two profiles
without address folding.
