# Experimental scalar register cleanup

This is a general checked-code optimization, not a new language feature.
The existing ABI, default compiler profile, signed controls and deployment
artifacts stay unchanged. A source program cannot select the optimization by
its name or a fixture characteristic. The option defaults to off.

## Behavior and assumptions

The checked path does not use the original straight-line allocator blindly:
loops, mutable state and typed intermediates need different lifetime facts.
After private allocation, recover two small machine-level opportunities:

- Keep an initialized aligned frame word equal to its register across a store
  proven to address the serialized Solana input region. Replace a reload only
  within a scalar read-only lifetime with the equal register; do not replace an
  address reload, copy to another register, frame write, register mutation or
  nonterminal branch. Recompute liveness before removing a now-unobserved
  private spill. Byte-level stores within a possibly aliased region kill facts.
- Retire a dead or equivalent scalar move or literal, including both slots of
  a wide literal, only with control-flow liveness and known register values.
  Keep branch entries, protected intervals, loads, stores, calls and error order.

The disjoint proof depends on the loader input and private stack being separate
VM regions. Exact provenance starts at entry r1. Unknown writes, syscalls,
control-flow joins and backedges are conservative barriers; the pass does
not operate in outlined handlers, verification-mode programs or native-leaf
allocation paths. All retained checks can still reject at the original point.
This is a local translation rule, not a proof of the whole compiler.

The Z3 test checks byte-addressed equivalence for 1/2/4/8-byte disjoint writes
and a negative overlapping-store control. Linked write checks are rebuilt
against the exact resulting bundle. Semantic equality is considered at
sufficient compute: fewer instructions can change compute exhaustion behavior,
as with other size/CU optimizations.

## Reproduce

From a clean checkout with pinned solders==0.29.0 and z3-solver==4.13.4.0:

    python -B -m unittest discover -s tests -p test_scalar_cleanup.py -v
    python -B -m scale.matrix.scalar_cleanup --out /tmp/scalar-cleanup.json
    python -B rootbit.py build INPUT.root --optimize-checked --scalar-cleanup -o /tmp/scalar-cleanup.so

The library API accepts scalar_cleanup=True with typed ranges and register
allocation. Bundles require inlined (non-outlined) code; a mixed bundle leaves
its legacy handlers unchanged. Do not use the flag to change production profiles.
The defaults do not request it.

Preserve exact source, signed transaction, initial and final account bytes,
fees, first custom error, CPI behavior, and rollback. Report per-call CU
regressions even when the total improves. The existing 49-workload local matrix
is distinct from Lean Core and external protocol parity. The previous release
benchmarks cannot establish a universal advantage from this one pass.

## Local experimental evidence

Base main: 6167fde2b7ed0e6f98ee5539443c8be95abd6460. On the 49 frozen local
workloads, the separate opt-in replay checks 278 matching signed cases:
221 cheaper, 57 equal, zero slower. 42 images shrink, seven stay identical.
The summed ELF sizes are 159,640 to 156,056 bytes; aggregate CU are 367,118
to 353,416 (3.73% lower). Aggregates have no implied mainnet usage weights.
No external application or other compiler is ranked by this pass.

## Second experiment: instruction accounting and reaching words

A restricted single-fixed-account, syscall-free ELF interpreter replayed the
same 2,800 stratified accepted historical inputs for each of the archived
3.4 compact, 3.4 exact-error, and first modern experimental profiles. Every
modeled execution reproduced the independently replayed signed LiteSVM state,
status and exact transaction CU count. This is a model-based per-PC count,
not a native runtime trace; it fails on unsupported opcodes and layouts.

Mean instruction counts modern minus historical compact:
private stack writes +12.23, private stack reads +9.22, conditional branches
+10.41, other arithmetic +7.70, non-stack loads +4.89, literals +4.34, account
writes +2.93, moves -7.19, other classes net +1.57. Total +46.10 CU. Some
differences represent additional validation or distinct optimization policies.
The compact build's shared errors and optimizations gated on compact errors
mean this is **not** an exact-rejection equivalence claim. Attempting to
separate its old error mapper from the compact flag encountered an unresolved
error_11 label in the old adaptive pass; that diagnostic was abandoned.

Two general rules extend the original opt-in scalar cleanup:
- Track established register/word equalities across forward control-flow
  joins, intersecting all incoming facts. Erase only a repeated exact read
  or an idempotent aligned private write. Kill facts on base clobbers,
  unknown or overlapping writes, calls, backward edges and protected
  intervals. Never insert an instruction or move a guard.
- Derive a register-only effect for the known compiler-owned shared ratio
  leaf by emitting its active policy separately and checking the entire
  instruction set. If any unsupported instruction, memory access, unknown
  edge, nested or external call occurs, retain conservative all-frame
  liveness. Keep all incoming registers live. Only a dead private full-word
  store can be removed under this summary. The emitted ratio leaf and
  rejection logic remain unchanged.

New tests exercise converging and divergent branch definitions, base
clobbers, partial and unknown writes, calls, loops, protected regions,
injected callee memory reads, live spill preservation, the actual linked
ratio, a separate signed oracle and a local Z3 equality and negative control.
A separate attempt to generate direct local RHS comparisons was discarded:
it increased two matrix cases above the original baseline and additional
cases above the first experiment. Do not enable it.

Against the first scalar-cleanup experiment:
- Finance extended 2,800 accepted inputs: 9,904 -> 9,720 ELF bytes;
  540,612 -> 535,888 aggregate CU (193.076 -> 191.389 mean).
- 7,878 paired historical/scaling cases, including both profiles over the
  same 2,800 inputs: 2,114 cheaper, 5,764 equal, zero slower.
- 49 local workloads, 278 signed pairs: 96 cheaper, 182 equal, zero slower;
  156,056 -> 154,960 summed ELF bytes, 353,416 -> 352,893 aggregate CU.
  Compared to baseline with scalar cleanup disabled: 236 cheaper, 42 equal,
  zero slower; 46 binaries smaller, three identical.
- No language syntax, default option, ABI or existing verification mode
  changes. The new rules leave outlined and native-leaf handlers unchanged.
  The restricted local trace does not establish parity for every external
  application. Full proof of the compiler remains outside this experiment.

### Full historical input replay

Reconstructed all 140,000 accepted rows from the pinned historical generator
(SHA-256 752b1a0d867e3ffc42b9d6ab9bf968eef3eea649866037396a0f11d02bc9f1e4).
Four images executed each input with the same signed transaction, initial
state and independent expected output: 560,000 local LiteSVM executions,
all matched. This is historical calibration, not a fresh independent
holdout and not evidence about rejection parity of the compact mode.

| Profile | ELF bytes | Mean CU |
|---|---:|---:|
| 3.4 compact | 8,840 | 147.563 |
| 3.4 exact errors | 10,288 | 204.228 |
| First scalar cleanup | 9,904 | 194.011 |
| Second scalar cleanup | 9,720 | 192.300 |

Stage two vs stage one: 52,497 cheaper, 87,503 equal, zero slower.
Against 3.4 exact errors: 65,417 cheaper and 74,583 slower despite the
lower overall mean. Against 3.4 compact: 9,475 cheaper and 130,525 slower.
The largest remaining mean gaps are concentrated in five of the fourteen
operations. Do not use a lower aggregate average to claim universal wins.

Full unit discovery split across six independent module shards: 1,162
test cases, 1,159 passed, three skipped for missing rustc/Node toolchain
requirements, zero failures. All fixture checksums and generated-file
checks matched. Initial attempt using a relative dependency path was
aborted because subprocesses changing working directory could not import
Z3; the final run used absolute dependency paths. No external Lean Core
replay or mainnet execution is claimed.
