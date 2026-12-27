# Range propagation across native calls

## Expected behavior

With typed ranges enabled, a checked scalar function may use an argument
bound only if it holds at every call that can reach that shared body.
Different paths can supply different bounds. An unknown u64 argument
contributes its entire domain. A successful call can expose a narrower
result to its own caller. Failed calls still return the first error and
roll back the transaction. Neither caller names nor mutable storage are
facts about another frame.

At an explicit two-way join, keep only facts about incoming immutable
values that hold on both paths. A proof from a skipped branch cannot
justify removing a check. Loops do not export body facts.

Use the same proof for deciding whether a small function can be expanded.
Keep shared code when expansion could duplicate a trap, an effect, an
argument evaluation or substantial code. Keep the ordinary lowering
when analysis is inconclusive. Wide arithmetic and dynamic writes retain
their existing verification boundaries.

Test independent uses including unit conversions and bounded inventory
calculations, mixed callers, unsigned boundaries, failure order, and
rollback. Measure final executable size and execution costs separately.
Distinguish comparisons on the same inputs from historical aggregates.
No benchmark identity is an input to the compiler.

## Implementation and review

The opt-in `typed_ranges` pass represents each scalar expression with a
checked u64 fact. Its interval describes a successful value. A separate
totality bit is required to eliminate a possible error. For example,
`(x + 1) / 2` fits half a word on success, but still has to reject
`x == u64::MAX`. A bounded walk of 128 nodes falls back to a full word
with no totality proof. The existing typed call signatures, binary IR
format, source spelling, defaults and wide ABI are unchanged.

Local calls are emitted in decreasing dependency depth. Record an
interval hull per parameter over all emitted calls before lowering the
shared body. Prove the return status at each call separately. A narrower
site cannot remove another site's status branch. The expansion rule
accepts only immutable names or literals, one use of each parameter in
order, and total bodies with at most three operations for a single site
or one operation for multiple sites. It never expands a nested callee.
This is a conservative heuristic, not a global cost optimum.

The initial implementation bypassed dependency validation when every
call was expanded. The binary IR regression now requires the same depth
error in both modes. The linker checks the entire graph even if the list
of emitted calls is empty. Branch joins discard new bindings and cached
expressions from either arm. The final guard on a proved comparison can
disappear. Its temporary order flag is still materialized.

With `register_alloc` also enabled, reuse a direct, aligned, full-word
stack load while its register is known to equal that location. Forget
the proof at control-flow joins, potential aliases, protected write
sections and unknown effects. Recompute liveness before removing dead
stores. This pass is disabled for native call frames and shared ratios.

## Evidence

Two independent examples in [test_native_facts.py](../tests/test_native_facts.py)
use the same input, initial state and signed transaction in each profile.
Their control disables typed ranges and retains compact math and register
allocation. These are targeted probes, separate from the 50 programs.

| Example | ELF control | ELF candidate | CU control | CU candidate |
|---|---:|---:|---:|---:|
| Unit conversion after a two-way join | 1,248 | 992 | 88 | 66 |
| Inventory with two sites and a shared nested call | 1,528 | 1,288 | 146 | 124 |

Against the **previous candidate** at `7200d97`, 40 of 50 ELFs shrank
and ten tied. Of 3,034 public cases, 2,220 cost less, 814 tied and none
cost more. Percolator went from 1,620,448 to 1,612,416 bytes. The 471
dynamic sites, 461 member words and 325 assignments were checked again.
Coverage remains 31 of 50 tags. Four observation or authority differences
and 18 budget differences with the Rust controls remain outside the
public comparison. These results measure the combined changes. They
cannot attribute the matrix gains to native propagation alone.

On the separate [finance replay](matrix/EQUIVALENCE.md), compiling the
same checked source with ranges enabled before and after this change
gave 56,400 to 55,384 bytes and mean CU of 1,161.578 to 1,151.865.
135,408 successful cases improved, 4,592 tied and none regressed.
The much smaller legacy arithmetic is a reason to investigate general
checked wide multiply/divide lowering next. Any replacement still needs
to preserve intermediate overflow, rounding, zero divisors and error order.
