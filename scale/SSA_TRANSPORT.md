# Returned words across copies and joins

## Required behavior

A scalar function may normalize an input long before the caller consumes it.
The caller can store that result, call another function or select between two
such values in a branch. Remove a redundant operation only when every value
that can reach the use justifies the same identity. A missing store, an
unrelated alternate value or a potential overwrite must prevent the edit.

For a service timetable, two schedules split a day into 96 and 48 intervals.
Either interval number is unchanged by `% 96`. A third schedule with 144
intervals breaks the property. An invalid route or a stale timestamp must
still fail before the updates. An overflow or a late rejection must roll
back the complete update.

For a sensor ledger, a reading is saved across a separate call computing
the sensor channel. A ten-bit reading is unchanged by `% 1024`. A maximum
reading of 1023 is changed by `% 1023`. Check the channel, calibration,
limit, cumulative total, update count, final reading and all rejections.

The [direct return pass](SSA_RETURNS.md) only recognized a use defined by
the call itself. Neither example needs a new language feature.

## Proof at the machine use

The [optimizer](../rb/machine_ssa_returns.py) tracks two independent
questions on the graph before any edits.

* Which definitions may supply the operand? Follow full-width register
  moves, private aligned eight-byte spills and reloads, and phi nodes.
  Mark versions reachable from a direct call's r2. Reject any version
  also reachable from another origin, including an input, immediate,
  narrow move, arithmetic result or an untrusted reload. This works
  across cycles without assuming an iteration count.
* Which values can the operand hold? Use the [fixed-point interval](../rb/machine_ssa_ranges.py)
  over all possible arms and callee returns, including error exits.
  Require the complete interval to fit the [identity rule](SSA_RETURNS.md).

The machine graph already checks direct frame access, private local
calls, no frame pointer escape and no external stores from callees. For
each frame word the optimizer also tracks whether every incoming path
stored that word directly since the last indirect store. A branch join
intersects these facts. Backedges must stabilize within 16 passes or
no reload is trusted. A direct store after an indirect store can restore
the word's eligibility. The contents must still have scalar return
provenance. This excludes even ordinary account stores that might be
safe with a stronger alias analysis.

Only r2 through r9 are candidates. No status test, call, load, store
or control edge is removed. Compaction relocates all surviving edges,
including calls to and within later functions. This pass does not prove
whole-program equivalence or general memory safety. It does not derive
ranges from caller-specific arguments or assume infeasible error arms.

## Reproduction in GitHub Actions

Use the pinned solver and LiteSVM environment in the same checkout.

~~~sh
PYTHONPATH="$PWD:$PWD/tests" python -B -m unittest -v test_ssa_transport test_ssa_returns test_ssa_cycles
~~~

The [programs and integer models](../tests/test_ssa_transport.py) use
the unified checked profile. For the control image, limit eligibility
to direct r2 call definitions as in revision `29327378`. The tests
decode both ELFs, check every retained instruction and target, and
check that the timetable has a real frame phi in the interval's slice.
The expected savings are two slots for the timetable and one for the
sensor. Widening the alternate schedule must preserve its remainder,
leaving only the independent day operation removable. The sensor at the
boundary divisor must preserve the entire image.

Ten signed transactions per variant compare both images with integer
models of the state change, first error and rollback. The VM helper
checks the payer, fee, account owner, balance and absence of inner calls.
The logs include ELF hashes, sizes, inputs, initial state and compute
units. Machine controls include an indirect overwrite on a later trip,
a fresh spill after such a store, a narrow copy, an unrelated bounded
value and a wide error return. These examples isolate the new rule.
They cannot predict savings on other workloads.
