# Skipping an inactive suffix in a bounded loop

## Behavior to preserve

A developer can already express a capped prefix without introducing a
new count error. For example, `for i in 0..1000` with only `if i < n`
executes the inner statements for `min(n, 1000)` indices. A separate
`require n <= 1000 else 713`, when present, must still run in source
order and report its own error. A zero count must leave every account
untouched, including when the body would have failed. A search guarded
by `if place == 1000` must still find the first matching live slot after
any number of holes and must respect all the statements in that iteration.

Before this experiment Rootbit could already lower a runtime count with
a hard cap and explicit `break`. The former introduces a rejection above
the cap. The latter is unavailable within complete passes over owned
account groups. Neither is a drop-in replacement for these source forms.
The fixed loop tested its guard up to capacity even after a miss became
permanent.

## Decision

Try `prefix_loops=True` together with `typed_ranges=True` for checked
compilation and linking. Preserve the comparison, changing only its false
destination. The transformed branch skips the private latch and reaches
the end of this fixed loop. The active path retains the original bound
and checked operations. Use the original branch in all other cases.

* The only statement of the fixed loop must be an if with no else.
  No prelude, trailing work, account reads or arithmetic may be elided.
* For `index < n`, `n` is an immutable input or snapshot. A false
  comparison stays false as the private index increases without wrap.
* For `local == literal`, the local is distinct from the private index.
  On a false comparison the only code that could change that local is
  skipped. By induction it remains unchanged in every later iteration.
  The body can freely update it on true iterations.
* Exclude slot reuse and dynamic loops. A complete pass over accounts
  must still visit and validate every member, even when an inner search
  can stop. A false presence bit or failed match says nothing about later
  slots. Never shorten a sparse scan from that evidence.

Compare signed execution, full account bytes, errors and rollback with the
policy off at several capacities and occupancies. Measure successful and
rejecting paths. Results assume sufficient compute and the usual compiler
and runtime trust boundaries. This does not extend whole-program proofs.

## Measurements

Run `python -B -m unittest discover -s tests -p test_prefix_loops.py -v`
with solders 0.29.0. Both builds use typed ranges, register allocation,
compact arithmetic and word proofs. Only the candidate skips the suffix.

| Program | Capacity | Work | CU before | CU after | ELF bytes both |
| --- | ---: | --- | ---: | ---: | ---: |
| Meter | 4 | zero | 71 | 46 | 1,040 |
| Meter | 1,000 | zero | 7,043 | 46 | 1,040 |
| Meter | 1,000 | one | 7,083 | 93 | 1,040 |
| Meter | 1,000 | full | 47,043 | 47,043 | 1,040 |
| Meter | 1,000 | above cap, error 713 | 41 | 41 | 1,040 |
| Search | 4 | first hit | 116 | 100 | 1,128 |
| Search | 1,000 | first hit | 6,092 | 100 | 1,128 |
| Search | 1,000 | last hit | 21,077 | 21,077 | 1,128 |
| Search | 1,000 | no match, error 704 | 21,067 | 21,067 | 1,128 |

At capacity 65,535 with zero work the original meter consumes the
200,000 CU budget and fails. The candidate completes in 46 CU.
This budget-dependent outcome is outside the sufficient-compute
comparison. Capacity 65,536 still fails static loop validation.
