# Shared code in v4 dispatch bundles

The explicit bundle option `outline=True` trades CU for size. The default
preserves previous binaries, including the frozen transfer comparison.

This C08 experiment compares identical checked source compiled with private
code and with shared code. The contract requires the same instruction outcome,
account state or rollback, transaction fee and inner instructions. The test
also checks the expected account and error for each input. The comparison
excludes execution logs, wall time and equivalence at arbitrary CU limits.

## Reproduce

Run from the checkout root with Python 3.13 and solders 0.29.0.

~~~text
python -B -m unittest discover -s tests -p test_outline.py -v
~~~

All seven tests must pass. Three require LiteSVM. If they are skipped, the
structural tests alone give no evidence of runtime equivalence.
Each output row gives the first selector in the table, private and shared
ELF bytes, total CU for each build, then the largest increase on one input.

## Independent workloads

The [fixtures](../tests/test_outline.py) use six checked handlers. Each
pair builds on its own before a single dispatch table combines all six.
The inventory pair scans a two-dimensional grid using nested bounded loops.
It receives or releases units, then checks capacity after writing the
account. Cases include a late failure, a mapped Custom(0) and a mapped
InvalidAccountData. The measurement pair divides calibrated observations
before taking their sum or average, stops at a requested prefix and skips
zero readings. The native pair updates capacity through two nested functions
whose shared native section must still relocate correctly.

| ELF scope | Private bytes | Shared bytes |
|---|---:|---:|
| Inventory pair | 6144 | 4976 |
| Measurement pair | 3688 | 3176 |
| Native pair | 1824 | 1544 |
| All six together | 11112 | 9152 |

The combined bundle ran 30 cases in each of two opposite handler orders.
All 60 pairs matched, with 10 successes and 20 rejections per order.
Each order used 12691 CU in total with private code and 13426 CU with
shared code. ELF size fell by 17.64% while total CU rose by 5.79%.
The maximum increase was 75 CU. A measurement path went from 359 to
434 CU because the call repeats inside a loop. The regression test
limits increases on this table to 80 CU per case and 7% in aggregate.
These bounds allow small implementation changes. They provide no global
CU guarantee. A program running near a metering limit needs paired tests
at that limit before changing its compilation policy.

## Machine-level checks

The separate assembler fixture keeps registers live across a three-trip
loop, materializes a two-word immediate and checks all restored values.
Both callers run success and Custom(0) paths at six frame layouts, giving
24 additional matched pairs. Four layouts used a shared procedure. Two
retained private code because the register spill area would exceed 4096
bytes. The 4000-byte gap plus an eight-byte local and 88 bytes of spills
tests the exact frame boundary. The next gap adds eight bytes.

Other checks require private code when an outside edge targets the middle
of a candidate block too small to split, when the jump offsets match but
the return codes differ, or when a caller has unsupported control transfers.
These negative structural fixtures never run as transactions. All runtime
tests execute locally on synthetic data.

Three inventory handlers also share a common procedure in both orders.
The 18 additional dispatch pairs cover successful and failing paths.
