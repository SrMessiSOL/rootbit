# Promise coverage and human review

## What the report must show

A reviewer should be able to tell which behavior was promised, which
cases ran and which exact program the evidence concerns. For each of
the 50 workloads, show the observed acceptances and rejections, the
oracle, its limits and three separate obligations.

* **OnlyIf** states necessary conditions for acceptance.
* **Works** states sufficient conditions for a call to succeed.
* **Effect** states what must hold after an accepted call.

Report a proved obligation only for an explicit declaration checked on
the measured candidate ELF, within the assumptions of the verifier.
A reviewer must still decide whether the declaration is strong enough,
what is missing and whether the assumptions apply. A source with no
declaration is **undeclared**, even if all its sampled calls match.
There is no percentage of economic completeness.

## Evidence rules

Use a `source` path in each `scale/promises/*.promise` to keep the
intended behavior separate from the program. Recheck every declaration
on every run using the [promise checker](../PROMISES.md). Bind the
source, declaration and image by their SHA-256
digests. A mismatched build, unproved obligation, partial matrix or
different Lean revision must stop the report. Keep independent examples
in `scale/promises` separate from matrix rows, even if they illustrate
the same rule. Never match on a program name or on similar behavior.

A `.property` file may establish a **ConditionalEffect** for selected
fields under an explicit condition. Bind it independently to the exact
matrix source and image. Report this declaration, its assumptions and
its line count separately. It does not entail admission or the full
effect. One program may have both kinds of declarations. Count its
implementation once and never add its conditional property to the
number of workloads with all three promises.

Repeat the signed local fixtures and compare them to `matrix.json`.
For row 50 use the pinned control and the exact matched observations in
`lean-scan.json`. Show excluded discrepancies separately. The extended
candidate, the alternate ownership policy, historical V16, and the
separate ledger and trading histories do not change this denominator.
The Lean comparison transfers no proof to Rootbit. The separate
[trading obligations](LEAN_PROMISES.md) address an arithmetic model
and signed histories. They leave row 50 undeclared at the ELF level.

## Measuring what a person has to read

Count physical lines, including comments and blanks, once per distinct
implementation and declaration file. Count shared handlers once across
selectors. List paths, digests and counts in JSON. Keep companions
separate. If the external checkout is absent, mark its size unknown
and label the subtotal as partial.

The measure covers the selected Rootbit sources and explicit promises.
Reviewers also need the ABI, assumptions, wiring, external dependencies
and verifier semantics. The count excludes those, plus test oracles,
generated evidence and proof machinery. Fewer lines alone cannot settle
whether the design is easier to audit.

After the [matrix run](README.md), use the same checkout and reports.

~~~sh
python -B -m scale.matrix.promises --out ../report --lean ../lean
~~~

This writes `promises.md` and `promises.json` alongside the original
reports. Omit `--lean` only to leave external source size unmeasured.

## Do compact predicates preserve the same promises?

For every local row with a declaration, check the original candidate
and another ELF compiled with only compact predicates enabled in
addition. Require the same source, declarations, assumptions and
proved claims. Repeat conditional proofs even on a row with a full
three-part declaration. Count each row once and keep conditional-only
results distinct. Keep independent examples outside these totals.

Replay all signed cases on both ELFs, including byte-identical pairs.
Match the original fixture and compare both receipts with the state
and error oracle. Report the size and CU costs of both profiles,
separate successful and rejected calls, and list each increase even
when the total falls. No default changes or per-program selection
follow from the comparison. The measurements concern execution, not
the time taken by the offline solver.

~~~sh
python -B -m scale.matrix.promise_costs --out ../report
~~~

The command checks `promises.json` and generates `promise-costs.md`
and `promise-costs.json`. The latter identifies the input report by
digest and includes both ELF digests and each signed measurement.
