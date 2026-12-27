# Choosing inline and shared regions

A smaller image can charge extra compute to an already expensive path.
A build should keep the inline image when a single measured transaction
regresses, even if other cases are cheaper. A caller may deliberately allow
a bounded number of extra units per case. Error codes, account state, fees,
observable calls and returned values must still agree for every case.

Rootbit already knows how to share functions and repeated regions. Use that
same linker with three fixed policies and keep all unrelated choices fixed.
The optional [nested policy](NESTED_CALLS.md) adds a fourth candidate.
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
reduced the calibration ELF from 9,984 to 7,104 bytes, with up to 78
additional units on one case. The [shared numeric proof](SHARED_NUMERIC.md)
now covers both callers of the 6,632-byte mixed image. A verified replay
showed 11 slower calls and 7,820 versus 7,260 total units. The strict
policy retains 6,808 bytes. Only the relaxed profile selects 6,632 bytes.
