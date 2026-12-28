# Unsigned low words in checked ratios

OnlyIf. Enable this experiment explicitly with typed range optimization. The
compiler must already be using its shared wide ratio helper. Only the low
32 bits of the input register may be live in the destination of a replaced
copy and truncation. This rule does not remove any guard.

Works. For any 64-bit input, including a low word with bit 31 set, the
sBPF MOV32 destination is the zero-extended low word. The high word is
computed separately. The range is exactly 0 through 2^32 - 1. Discarding
the high word of the copy cannot change the upper digit in the source.
This is a local representation argument and assumes the same instruction
semantics and sufficient compute.

Effect. Quotients and rounding, division by zero, overflow, ordered
rejections, committed account bytes and failed transaction rollback must
stay unchanged. Keep the existing helper when the experiment is off.
The ELF proof checks the emitted helper and the listed financial selectors
under the existing paired-cut and local-call assumptions. It does not prove
the compiler, arbitrary programs, external CPIs or compute exhaustion.

## Reproduction

Use the locked LiteSVM and Z3 versions from the program matrix workflow.
Run from the repository root in a POSIX shell.

```sh
python -B rootbit.py --range-opt --compact-errors --compact-ratios compare/full.root -o /tmp/ratios.so
python -B compare/proof34.py --range-opt --compact-ratios
PYTHONPATH=tests python -B -m unittest test_compact_ratios
PYTHONPATH=tests python -B -m test_compact_ratios
PYTHONPATH=tests python -B -m test_compact_cpi
```

The measured financial candidate is 8,368 bytes, SHA-256
`2ed31c92a614bcc878cfb042462bf5acece5628d8675d5f681ba279ff01bafa5`.
The same flags without compact ratios yield 8,392 bytes on 91d1ab4.
The historical specialized compact37 build of rootbit-tools at 20ccc26
is a diagnostic control. It has a different optimization policy.

| Profile | ELF bytes | 896 commits CU | 896 rollbacks CU |
|---|---:|---:|---:|
| Specialized compact37 | 6,688 | 96,599 | 51,609 |
| General range optimization | 8,392 | 124,549 | 53,389 |
| General with compact ratios | 8,368 | 122,812 | 52,888 |

Use Lean-Client/lean-rattle at d9db05979dbe443e50ad96aaa45c0f5a1b36365a.
Select IDs 0 through 63 per selector from compare/full.py with --joint
350035. Each input has a distinct rejection derived with seed 350036.
The state starts with 48 bytes of 0x4b. Keep transaction bytes and fees
identical and require the oracle state or error 1 with rollback.
320 commits and 138 rollbacks improve, all other costs tie. Selectors
3, 4, 5 and 7 account for 24,667 of the original 27,950 CU gap and save
169, 160, 690 and 384 CU respectively. Selector 6 saves another 334.
The unresolved gap on the four is 23,264 CU. These results concern this
stratified sample, not an estimate of all workloads.

## Independent checks and decision

On the 49 existing local models the experiment saves 24 bytes each in
vesting, SPL Stake Pool deposit and SPL Token Swap and 40 CU across
14 executions. These models are narrower than their upstream protocols.
The other 264 executions tie. The linked Core comparison appends this
experiment after bounded clears and keeps its original scoring cohort.
The Token-2022 comparison measures separate CPI and account scan options.

Keep this opt-in. Require fresh reproduction on programs outside the
design set, unchanged successful and rejecting behavior, identical
checked memory coverage, no increase in any measured CU or ELF, and a
review of assumptions and capacity limits before considering a default
change. A smaller sample mean alone is insufficient.
