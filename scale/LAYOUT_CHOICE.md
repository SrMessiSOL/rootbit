# Choosing inline and shared regions

A smaller image can charge extra compute to an already expensive path.
A build should keep the inline image when a single measured transaction
regresses, even if other cases are cheaper. A caller may deliberately allow
a bounded number of extra units per case. Error codes, account state, fees,
observable calls and returned values must still agree for every case.

Rootbit already knows how to share functions and repeated regions. Use that
same linker with three fixed policies and keep all unrelated choices fixed.
Evaluate each distinct binary through a caller-supplied checker and replay.
Require identical ordered case identifiers and equal receipts. Abort on
invalid samples, an unverified baseline, a replay error or a disagreement.
If a required checker cannot certify another candidate, the evaluator can
raise `UnverifiedLayout` before replay to exclude that image with a recorded
reason. Other errors propagate. Rank
eligible candidates by bytes, worst increase, total units and declaration
order. Record the binary digests and per-case costs for independent replay.
No implicit profile and no change to the default build.

The caller must supply deterministic, independent receipts for all relevant
effects and validate the candidate's applicable linked obligations. A
passing profile only constrains the cases actually measured. This is whole
image selection over existing region choices, not arbitrary per-call
inlining or a proof for unseen inputs. Keep capacity boundaries, errors
and late rollbacks in the workload. Rebuild the profile after changing
routes, input distributions or the execution environment.

## Signed replay

Run `PYTHONPATH=tests python -B -m test_layout_choice` to generate the
same `layouts.json` as the matrix job. There are 30 mixed cases, 17
lending cases and seven calibration cases. The strict policy kept the
inline profile for each workload. Allowing 100 extra units per case
reduced the calibration ELF from 10,336 to 7,544 bytes, with up to 95
additional units on one case. The mixed image could shrink from 6,808
to 6,632 bytes but moving a numeric selection split the verification
interval. Both policies exclude it. A separate diagnostic replay, without
that proof, showed 11 slower calls and 7,820 versus 7,260 total units.
