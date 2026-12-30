# Post-layout result words

## Expected behavior

A checked binding such as `let saved:u64 = occupied + take` may be used
after a second checked write. Preserve its original value, the evaluation
order, all account writes, original first failure, fees and rollback.
Do not alter any checked expression or change syntax. A later write that
would overflow still has to reject, even if the saved result is unused.

## Decision

Research candidate only. The recorded pre-#99 trace attributed 12.23
additional stack writes and 9.22 additional stack reads per historical
input to a comparison with a compact build with different error behavior.
The result predates the three new passes. It does not establish how often
this specific pattern survives those passes or how much CU it can save.

The existing allocator runs before fixed layout. Scalar forwarding excludes
store consumers and cannot rescue a value when its register is overwritten.
Folding frees registers previously used to address accounts. Only after
this fold, and only with explicit `result_words=True` plus scalar cleanup
and fixed layout, consider a scalar spilled to an aligned private slot
and reloaded once for its final uses. Every memory base
must be either the input pointer or the frame pointer. Reject unsupported
layouts, partial frame access, protected writes, calls and loops.

Allow no intermediate slot reader, other entry or nonterminal branch.
Require that the slot is dead after the reload. Terminal failure edges
set a literal status and exit. For an immediate store whose source dies
there, reuse
the source if unchanged, otherwise snapshot its original value in a
register dead on entry and exit and untouched throughout that interval.
For a value used in subsequent calculations, keep the original destination
and reproduce its exact value. Copy at the reload if the source survives
or at the spill if the destination is untouched until the reload. Reject
the interval if both conditions fail. This keeps the continuation unchanged.
An unmatched case leaves the original instruction stream alone. This is
a local translation argument with sufficient execution budget. No claim
about reducing allocated frame size, arbitrary code, CPI, or external
protocols is implied.

## CI experiment

The first trial at 94b1add2 required an immediate account store. It reduced
just one of 49 programs by 16 bytes and saved 8 CU across 278 cases, below
the two-program threshold. Repeat the same tests and controls after
allowing the final value to flow into subsequent calculations.

GitHub Actions compares the candidate against #101 at 5ed6346e.
Use Python 3.13, solders 0.29.0 and z3-solver 4.13.4.0 with an empty
output directory on the runner.

~~~sh
PYTHONPATH=. python -B tests/test_result_words.py > "$OUT/result-words.jsonl"
PYTHONPATH=. python -B -m scale.matrix.result_words --out "$OUT/result-matrix.json"
~~~

The first command includes barriers, forced register clobbering,
a deliberately wrong output, and two delayed-write source variants.
The second toggles only this new option over the same full policy,
using the usual independent receipt checks. Record the checked-out SHA
and all artifacts. Require no regressions by ELF or case CU, matched
outcomes, and actual improvements in two independent programs before
proposing integration. A successful machine pattern alone is insufficient.
If no useful source cases improve, retain this as a rejected experiment.
