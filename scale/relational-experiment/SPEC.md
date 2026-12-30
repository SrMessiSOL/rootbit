# Proof-guided relational arithmetic experiment

Behavior first: every checked unsigned operation must produce its mathematical
result or the same original error in the same order; successful invocation
commits the same accounts and rejection rolls back all effects. Admission,
signer, owner, layout, duplicates, custom guards and explicit checks are
unchanged. A runtime arithmetic check may be omitted only if the relation at
that exact evaluation point implies the operation lies in [0, 2^64-1],
including success of earlier checked operands. No postcondition is assumed
as an entry precondition. Facts are derived from independently decoded input
widths, scalar snapshots, successful evaluated guards and checked arithmetic.
No user-supplied assertion is trusted. The first experiment supports
a forward scalar IR slice: add/sub, constant multiplication, branches,
immutable/mutable lexical locals, fixed field snapshots and simple writes.
Unsupported operations/effects and proof budget exhaustion retain code.
No optimizer rule depends on program name or fixture hash.
Two independent workloads: allocate/refund bounded quantities and move
between distinct account balances under a common cap. Include rejection
paths, near-u64 boundaries, exact errors and full account rollback.
Compare the strongest existing local Rootbit configuration and the same
configuration plus this single pass; separately compare freshly built
Rust and Lean-SVM peers if tools can build matching behavior. A hand-coded
proof-informed peer is also required to assess whether the difference
is automatic compiler inference rather than impossibility in the other language.

## Implementation and scope

Enable the pass via `--optimize-checked --relational-bounds` or the
`compile_program(..., typed_ranges=True, relational_bounds=True)` API.
Default is unchanged; the benchmark additionally enables the profile flags
recorded in evidence/rootbit_profile.json. The proof analyzer starts only
on eligible optimized checked scalar IR with no dynamic native loops,
outlined functions, grouped/indexed paths, header transformations or slot
reuse. It separately models every fixed field read as a new ranged word:
only a lexical snapshot preserves correlation. A fresh selector chooses an
entire incoming state at an if/else join, including its reach condition and
all visible local values. Checked expression math is affine over integers;
after an operation succeeds its value is constrained to the unsigned range.
The proof query for that operation is built BEFORE learning its success.
The emitter can elide the guard only on UNSAT of the negation. A shared AST
node within a statement is never justified by a later evaluation of itself.
Unknown statements, unsupported loops and effects, and exhausted budgets
retain the guard. Each program has its own Z3 context. Each query gets
100,000 solver work units with seed zero. Reproducibility assumes the
pinned solver version. The pass adds no ownership or synchronization assumptions.

Independent review decodes the linked baseline (not the compiler AST or
proof log), proves the removed branch's taken edge is unreachable on the
fixed ordered account ABI, and reconstructs exactly the 3-instruction
deletion (the guard plus its now-unused error return) in memory. The emitted
candidate matches the reconstructed bytes exactly. Both linked images
also satisfy the fixed-shape success postconditions. The peer ELF check
accepts only the exact stripped v3 executable segment, optional unused
disjoint read-only LOAD segment, no relocations or dynamic table, and an
acyclic supported CFG. A backward branch to a prior return is allowed
only if the independently validated graph is acyclic. It never changes
the executed ELF or assumes the result of a Rust or Lean arithmetic
helper. Runtime controls separately cover invalid shape, permissions,
owner, duplicates, error order and full state rollback. This is bounded
model verification, not checked translation of every Rootbit feature.

Peers are neutral, direct ABI implementations. Rust checked uses checked
add/sub; its manual variant uses wrapping arithmetic justified by the
same dominating requirements. Lean checked uses checked operations returning
the same error 11; manual variant uses UInt64 arithmetic and the two explicit
Nat lemmas in Peer.lean (Lean checked these lemmas during elaboration; no
claim that they prove all properties of the emitted binary, which is checked
separately). No unsafe production deployment; all accounts are synthetic local
LiteSVM fixtures. All peer executables are stripped using the same
llvm-objcopy procedure; Rootbit emits its native minimal ELF directly.

## Reproduction and limits

Use this revision on top of signed scalar commit
`6ba6779841fae9aadc23a6f0c6a707ced68665ff`. Use Python 3.13.9, solders
0.29.0, z3-solver 4.13.4.0, a clean checkout and an empty evidence
directory. Use the Solana platform toolchain with rustc 1.95.0-dev
(96d65bc22), LLVM 22.1.2, Lean 4.36.0 (611c117b) and lean-svm
2877e6d396ec44fe2b3a411ef7ca1aa726c3e910. The Windows validation reused
the eight pinned stripped Rust and Lean ELF images from the earlier Linux
build. The commands below rebuild those peers when their toolchains are
available. A fresh peer rebuild on Windows remains untested.

~~~sh
export PYTHONPATH="$PWD:$PWD/tests"
d=scale/relational-experiment
python -m unittest test_profile_defaults test_relational_bounds test_combined_scalar
python tests/test_combined_scalar.py > /tmp/independent.jsonl
bash "$d/build_peers.sh" "$PLATFORM_TOOLS" "$LEAN_TOOL" "$LEAN_SVM"
for flag in --no-scalar-cleanup --scalar-cleanup; do
  python "$d/build_rootbit.py" "$flag" && python "$d/matrix.py" "$flag" &&
  python "$d/replay.py" && python "$d/linked_check.py" &&
  python "$d/check_expected.py" || exit 1
done
~~~

Each run replaces the previous evidence. Preserve each directory separately
to compare all four Rootbit profiles. The matrix records per-case costs,
fees, outcomes and source/ELF hashes. Seeds 972602 and 972603 generate
the two peer corpora. Each run covers 2,932 inputs × 6 profiles with
17,592 matching receipts and 62 rechecked symbolic obligations. The
independent test adds 232 inputs including equivalent source variants,
928 matching receipts and four deliberate wrong-state controls.

With scalar cleanup on, the two proof-guided ELF images shrink by 24 bytes
and use one fewer CU on success. Refund costs 45 CU and move costs 67.
The matched manual Rust peers use 45 and 65. The manual Lean peers use
36 and 56. The experiment isolates an automatic compiler transformation.
It establishes no general language ranking.

The initial timer produced different Timelock images at the same revision.
Windows could emit 4,520 to 4,544 bytes as solver time changed. The fixed
work budget retains six inconclusive checks and yields 4,544 bytes on the
combined profile. The previous 25-case improvement is withdrawn. With
either scalar setting, proof-guided arithmetic alone now improves 16 of
278 paired cases across 49 programs. The other 262 tie. Five images shrink,
none grow. With scalar cleanup on, summed CU go from 344,786 to 344,764
and bytes from 148,856 to 148,752. These totals use the policy in
`expected.json`, which differs from the earlier scalar-only study.
