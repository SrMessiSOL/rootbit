# Reserve ledger division costs

Measure the actual 48 transactions in the [peer comparison](RESERVE_PEER.md).
The question is how many compute units of the difference occur in the
two restoring division loops. The contract, state, wire bytes, fee payer,
first error including its instruction index and rollback stay the same.
An identity instruction has no account, register or control effect. Added
instructions change compute usage, so the experiment requires sufficient
budget on the original signed messages and never changes their limits.

The [Actions workflow](../../.github/workflows/reserve-division.yml)
rebuilds both sides, requires the published totals, and invokes this in
the pinned compiler checkout with the same Python and VM as the base run.

~~~sh
export PYTHONPATH="$PWD:$PWD/tests"
python -P -u ../harness/scale/matrix/division_profile.py ../results
~~~

Read the original executable. Identify loops as cyclic components of the
control-flow graph. Count each component's entry over the full transaction
sequence with a one-CU identity move. Require exact per-message agreement
with the two independent predicted visit vectors. Empty reserves, zero
rates, funded reserves and early rejections distinguish the two loops
and the account scan. Rust can use a single-word division and skip a
zero quotient limb. Count its actual executed loop bodies separately.
Rootbit requires 128 visits to both header and latch per division.

Insert a move before each instruction in disjoint subsets to count
execution without exceeding the original budget. Relocate every branch
to the first probe, keep wide immediates indivisible and invert the
mapping to recover the original text. For each probe build, require the
same signed receipts and independent expected state. A single and a
double entry probe must add exactly one and two CU per executed call.
The sum of all disjoint deltas must reproduce every original CU charge.
The original linked proof covers selected accesses on Rootbit's original
ELF. It does not certify these instrumented images.

Stack loads and stores are a subset of loop costs. All setup, result
extraction, fast paths outside the cycles, record access and dispatch
remain in the remainder. The measured difference is an attribution under
the two pinned implementations, not a prediction of removable CU.
The uploaded JSON contains tool versions, source and image hashes, probe
sites, invocation counts, transaction and state digests and per-case CU.
