# Checked composition experiment

Owner-directed follow-up to scalar integers. Public C07 and C08 stay open.
Specify behavior before lowering. Risk must sum only the requested interval
using a nested model. Sensor calibration must update only selected elements
and roll back earlier writes on overflow. Ledger updates must preserve both
limbs of every untouched balance. Require bounds checks on empty and nested
views. No implementation may depend on a program name or layout fingerprint.

## Design and failure log

The first three source programs were rejected by the scalar pass at line 3.
The original declarations only handled scalar types, and calls meant casts.
Keep the explicit checked integers directive. Extend the same scalar lowering
and reuse v4's physical access checks, account permissions and loop backend.

* Record declarations expand in field order without padding. An account
  can contain a nested record with its own fixed or bounded array. Resolve
  the length against the containing record. Metadata maps paths to storage.
* Index in elements, check the logical length first, then use a checked
  physical span. Use bytes up to 32 bits and one or two u64 limbs above
  that, with the scalar little-endian encoding. The limit of 1,024 physical
  entries applies per span, subject to program size and backend limits.
  Retain direct indexed access even for small arrays in this mode. We
  replaced an initial backing-name suffix test with an explicit frontend
  setting so legacy source names do not select code generation.
* The first generic packer still referenced a removed key variable on
  single-word stores. Risk exposed the NameError. Route every width through
  the supplied field list. Test both whole fields and individual elements.
* A slice is a live alias. Its half-open endpoints are captured once.
  Recheck its absolute end against the current root length at use, including
  len. An invalidated slice returns error 13. Regrowth can restore access,
  and truncation leaves unused bytes unchanged. Push and truncate only
  resize bounded account roots. An input slice cannot be written.
* Expression functions accept scalar arguments and produce a scalar. Methods
  use a read-only record receiver. Bind parameters lexically and expand
  calls with a depth limit of 16. Reject recursion on expansion. The first
  nested method test used the reserved identifier read. Keep the existing
  keyword policy and use get_value. Function bodies are checked when called,
  so unused declarations do not establish successful type checking.
* Sample log deliberately pushes and truncates before reading the old
  view. Both capacity rejection and stale views must roll back all writes.
  After initial tests we moved the sensor array into a record and the
  ledger array into two nested records. All 332 cases still matched.

## Results

[Per-transaction evidence](evidence/composition.csv). Seed 842. Four
independent in-repo programs plus generated copies for all ten types.
The oracle uses Python values and complete expected bytes. Compare owner,
lamports, payer fee, exact errors, output, rollback and instruction bounds
in signed local LiteSVM transactions. No live transactions. The four
programs also have identical API, default CLI, --no-specialize and
RBB round-trip ELFs.

| Program | Accepted / cases | ELF bytes | Peak CU |
| --- | ---: | ---: | ---: |
| [Risk window](risk_window.root) | 33 / 72 | 4576 | 4267 |
| [Sensor calibration](sensor_batch.root) | 40 / 72 | 2976 | 1647 |
| [Ledger](ledger_batch.root) | 21 / 72 | 4448 | 366 |
| [Sample log](sample_log.root) | 4 / 36 | 4160 | 481 |
| Ten input to account copy kernels | 40 / 80 | varies | varies |

138 successes, 23 expected arithmetic errors and 171 bounds failures.
The rejection-heavy corpus measures edge behavior, not typical workload.
The 3,369 Rust scalar comparisons and 400 earlier transactions reproduced
their CSVs exactly. All 1,830 archived rows, 132 native loop cases and 350
collection cases matched. The LF suite passed 127 of 128 before the final
nested array extension. Windows denied symbolic link creation in
test_style.Style.test_roundtrip (WinError 1314), also present before this
work. Replayed 21 focused unit tests and the 332 transactions on final code.

## Reproduction and limits

Use the checkout and dependencies in [INTEGERS.md](INTEGERS.md). Run its
regression commands and then run from repository root:

    python -m unittest discover -s tests -p test_composition.py
    python scale/run_composition.py ../compare ../composition-reg

No arrays of records, record-valued returns, mutable self, unrestricted
statement functions, recursive calls, borrow checking, CPI composition or
formal proof yet. No full logical SDK support. Generated checks and inlining
can grow code and compute. The next design test is a record collection
with a state update through a method and a second independent workload.
Measure before extending the inliner further. No automatic migration claim.
