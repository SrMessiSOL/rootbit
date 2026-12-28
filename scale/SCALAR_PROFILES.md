# Independent scalar choices

## Contract before rollout

Changing the representation of a scalar, choosing a shorter comparison
and reusing a known literal are separate decisions. Each must preserve
the wire layout, signed range, first checked error, account effects,
fees, CPI and rollback under sufficient compute. No source annotations
or application names belong in the optimizer. All options default to
false. Historical builds must keep their digests.

* `compact_predicates` enables the existing direct comparison lowering
  in a linked program. Retain the old fallback under frame pressure.
* `signed_word` requests a single-word representation only where every
  signed operation is covered. Keep the old representation otherwise.
* `reuse_literals` requires register allocation and typed ranges.
  In an outlined build the selection of shared blocks depends on the
  original instructions. Keep the input to that selection unchanged.
  After selecting shared code, keep every callee, stub, protected
  write and both sides of each call boundary intact. Reuse literals
  only in the remaining straight-line caller code. Include the case
  where the selector found no shared procedures.

Try each option separately and every combination. Count regressions
per call on both successful and rejected histories. Compare the same
program with the same layout. Separate static ELF size, CU and actual
functional coverage. Keep experimental choices out of the default
profile until a change has both portable evidence and independent review.

## Moving from the combined scalar experiment

The [earlier scalar_words experiment](https://github.com/SrMessiSOL/rootbit/pull/97)
grouped three choices. Replace its experimental `scalar_words=True`
argument on a typed bundle with the explicit options below. Keep the
existing wire, dispatch and arithmetic options for that bundle.

```python
dict(register_alloc=True, typed_ranges=True, compact_predicates=True,
     signed_word=True, reuse_literals=True)
```

Literal reuse now runs after selecting shared code when outlining is
enabled. A migrated program can therefore have a different ELF and
execution cost from the old experiment. No legacy flag is required.

The [linked scalar test](../tests/test_signed_word.py) replays the six
operations and nine-by-nine input grid from that experiment. Each pair
checks the same signed transaction, fee, first error and resulting bytes
against the default scalar settings and a Python integer oracle. Signed
multiplication keeps its previous representation. On these 486 trials
405 use fewer CU and 81 tie. The test rejects an increase on any trial
or in any of the six images. These counts exclude the matrix below.

```sh
python -B -m unittest discover -s tests -p test_signed_word.py
```

## Representation and scheduling

For an eligible signed i64, flipping bit 63 maps the two's-complement
wire word for `x` to the unsigned order key `x + 2^63`. Reading and
writing use the same involution. For addition and subtraction, recover
the right-hand magnitude using an ordered unsigned subtraction from the
bias. The checked result must stay in `[0, 2^64 - 1]`. Converting a signed
difference to u64 must also reject a nonnegative result above `2^63 - 1`.
Unsupported expressions, records and function calls use the old lowering.
There are no signed word values in CPI payloads or account layouts.

Replacing or deleting redundant immediate loads can change which regions
are profitable to outline. The earlier combined experiment moved calls
onto some short paths. Comparing the same recipe with the signed change
disabled produced the exact same 1,534,384-byte V16 image as the earlier
experiment (SHA-256 `302131e6c398a27a695b541ce2ea82cc7d15d5e73e9d5219a02bcec6b03267b0`).
The 317 increases in that build can therefore occur without changing i64.

Freeze shared regions, nested procedures, call stubs and their adjacent
instructions first. A register value is reusable only along a single
fallthrough path. Labels, calls, unknown effects and the frozen intervals
invalidate it. Account write regions are protected. Remap labels, loop
edges, section boundaries and the selected call intervals together.
Keep unchanged handlers for unsupported transfers, contract verification
and pending fixed store checks. The linked tests inspect actual control
flow, shared code, account reads, writes and rollback on their fixtures.

## Reproduction and limits

The [matrix](matrix/README.md) runs all eight combinations on 49 local
contracts and models. It also tests the combined choice on the pinned
V16 economic cycle. Both scalar controls enable ranges, compact arithmetic
and register allocation. A more expensive V16 execution or receipt
difference fails the comparison, including control histories. The default
and historical range reports remain independent.

| Experiment | Control bytes | Candidate bytes | Control CU | Candidate CU | Lower CU | Higher CU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 49 local workloads, 278 cases | 159,840 | 149,328 | 367,170 | 350,506 | 162 | 0 |
| V16, 2,756 primary calls | 1,558,608 | 1,544,088 | 48,526,740 | 48,373,813 | 1,980 | 0 |
| V16 including controls, 3,743 calls | 1,558,608 | 1,544,088 | 65,219,880 | 65,018,229 | 2,882 | 0 |
| Lean Core subset with scan, 866 scored histories | 174,648 | 157,208 | 1,566,689 | 1,490,547 | 865 | 0 |

The 49 programs have 28 smaller images and 21 ties. Signed word alone
changes none of them. Both compact predicates alone and the full combination
must avoid larger images and higher per-case CU on those programs. The other
combinations are diagnostic. The V16 rows overlap. Compared with the earlier
experiment, delaying literal reuse costs 9,704 extra bytes and 11,654
extra CU on the primary calls in aggregate. It removes all 317 increases
against the control in that sample. The control and delayed builds have
362 static calls each, compared with 371 for early reuse with comparisons.
The delayed V16 digest is `9e97076af2e3e0d6c058202f6fb4775bc57be22a1aef0441647e3b0d89da1992`.

Lean Core now supplies row 50. This table compares against its original Rootbit build.
Only that row also enables compact scan. The scan-only check still
requires identical handler bytes. A separate link checks scalar code
against the same reference and the same per-handler memory site counts.
The scored rows include 36 existing error differences. Three additional
unsupported trades remain unscored. The 830 strict matches in 869 histories
do not imply coverage beyond the tested subset. Row 50 and the direct
comparison to Lean restrict the CU totals to those 830 matches. The
866-case diagnostic above is internal to Rootbit. V16 remains separate.

## External staking fixtures

The six-route staking programs use external fixtures from a local
development study. Supply trusted copies outside the compiler checkout.
The scripts require pinned content and create only local LiteSVM banks.
Use the same Python and dependencies as for the matrix. Do not use a
funded key or a live deployment.

~~~sh
python -B -m scale.matrix.staking_pool --source ../metadata/size-study --out ../report --profile compact_predicates --profile signed_word --profile reuse_literals --profile compact_predicates,signed_word --profile compact_predicates,signed_word,reuse_literals --profile compact_predicates,signed_word,reuse_literals,compact_scan
python -B -m scale.matrix.staking_legacy --source ../metadata --mint-dir ../metadata/size-study --rust ../metadata/stake_rs.so --out ../report
~~~

The first experiment keeps the same 184-byte pool, including deferred
claims. Each profile covers 10,684 calls in two phases including 164
rejections. Small histories use two users with varied PDA bumps. Full
histories use 1,000 participants and settle after expiry. Identical
images reuse observations. The independent ledger checks payouts,
principal, reserves, retirement and account closure. Each replay also
checks the first error, signed transaction, account bytes, fees and CPI.
The flow check validates the linked entry boundaries. This is a sampled
comparison under sufficient compute.

| 184-byte pool | ELF bytes | Sum of CU |
| --- | ---: | ---: |
| Control | 31,688 | 68,376,733 |
| Direct comparisons only | 29,784 | 68,211,068 |
| Signed word only | 22,416 | 66,249,321 |
| Literal reuse only | 31,688 | 68,376,733 |
| Comparisons and signed word | 20,336 | 66,079,328 |
| All three | 19,880 | 66,016,056 |
| All three plus [compact scan](COMPACT_SCAN.md) | 19,864 | 65,862,688 |

The second experiment uses the old 168-byte layout on both sides.
The frozen Rust pilot and a local Rootbit source variant both report
`InvalidArgument` for recovery with outstanding principal or positions.
That variant explicitly maps two application guards. A second Rootbit
build retains the original `Custom(13)`. The test requires all 48
original error differences to remain visible, and compares the actual
VM results without translating receipts. Both Rootbit builds use the
same compiler settings. The variant matches all 408 sampled outcomes
and effects, and costs 24 extra ELF bytes versus the original guards.
Successful calls use 2,425,080 CU against 3,077,316 in Rust. Rejections
use 179,520 CU against 38,856. This result leaves work on failure costs.
It does not establish full equivalence or a migration path between layouts.
