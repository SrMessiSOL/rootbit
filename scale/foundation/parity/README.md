# Validation and compute on the same signed inputs

## Contract

For unblock, close the canonical wallet entry, credit its lamports to
the signing authority, and decrement only the configuration counter.
Check writable roles, ownership, size, program ID, both canonical PDAs,
markers, authority and counter before accepting the change. No CPI.

For withdrawal, require the signer, writable vault and token accounts,
the exact SPL executable, owned layouts, initialized token state, the
vault address at its stored bump, its canonical ATA, vault marker,
administrator, mints, source authority, positive amount and two legal
bucket kinds. Apply both bucket charges at the same VM clock, recording
every SPL transfer and the exact fee even if a later instruction fails.

Both models specify rollback and the first visible error, including its
instruction index. Keep the published 8 unblock and 22 withdrawal cases
unchanged, including successful calls, late failures and refill arithmetic.
A separate group of rejection cases checks the validation policy. Never
pool these cases with the 30 cost comparisons. Reuse the same signed bytes
for every image and both repetitions. Require the same state for every
account, the same CPI order, account order and payload, and the same fee.

The two Rootbit sources are unchanged. The same toolchain must rebuild
both original Pinocchio programs and their validation variants. Retain
the original as a cost control on the shared corpus. Measure the change
from adding checks to the reference and the remaining difference to
Rootbit separately. Compare compact scanning as a separate compiler option.
Do not attribute the residual to the language. The Rust and Rootbit
programs differ in dispatch, layout handling and instruction coverage.
The tests cover the stated account shapes, bounded inputs and budget.
They do not prove complete equivalence for arbitrary transaction data,
alias combinations, logs, time or depleted budgets.

## Reproduction

Use a clean trusted checkout and Python 3.13 with the project's pinned
solders 0.29.0. First [build the four Rust images](pinocchio/README.md)
from the same upstream revision and lock. Set IMAGES to that output
directory. Supply EXPECTED_SHA from the reviewed Rootbit commit.

~~~sh
python -B -m unittest discover -s tests -p 'test_foundation_parity.py' -v
python -B -m scale.foundation.parity.run --expect "$EXPECTED_SHA" --images "$IMAGES" --out ../parity.json
~~~

The runner checks the pinned build manifest and image digests before
execution. It binds the corpus order to the transaction and starting state
of every case. The report includes generated Rootbit source digests,
compiler flags, ELF sizes and hashes, case names, fees, errors, state
digests, inner calls and CU. The tests deliberately change the first
error, remove a CPI and drop a state change. These controls must fail.

## Observations

The ordinary Rootbit column uses the same scan and arithmetic options
as [the transition suite](../transition.md). It is a comparison build.
No compiler defaults changed. Original and matched are two Pinocchio
builds made from the same toolchain. Each number sums one run per case.

| Workload | Cases | Original | Matched | Rootbit | Compact scan | Compact scan and inline bump |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Unblock | 8 | 996 | 55,626 | 55,590 | 55,518 | 55,518 |
| Withdraw | 22 | 113,490 | 171,595 | 171,848 | 171,532 | 137,689 |
| Total | 30 | 114,486 | 227,221 | 227,438 | 227,050 | 193,207 |

On the 9 successful cases the ordinary profile used 76,412 CU against
76,249 for matched Pinocchio. The other 21 calls rejected and cost
151,026 versus 150,972 CU. Across all 30 the remaining difference was
217 CU (0.096%). Rootbit used fewer CU on 22 and more on eight. Its two
largest extra costs were the wide-product rejection (+559) and success
(+545). This small aggregate gap only describes the selected workloads.
An earlier Pinocchio adaptation duplicated some checks. Its larger totals
are discarded. The other 114 Pinocchio cases were not rebuilt here.

The 13 additional unblock checks and 20 withdrawal checks are outside all
cost totals. The matched Pinocchio and all three Rootbit images had the
same first error and unchanged state on those requests.

Compact scanning alone left five cost increases. The last column also
enables the existing explicit-bump option for every build. Unblock uses
canonical addresses and its bytes are unaffected by that option. For
withdrawals, the Rootbit image grew from 11,560 to 11,704 bytes versus the
ordinary profile. The combined option had 28 lower costs and two ties
against matched Pinocchio. This is a tuning comparison. No equivalent
optimization was tried on Pinocchio. The original references also contain
unrelated operations. Neither result establishes a language advantage.
