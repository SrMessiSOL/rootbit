# Rootbit v4 · program matrix

Which improvements hold across workloads as complexity increases? A small
program should keep its existing strengths. Adding a new protocol must
never require its name, constants or ABI in the optimizer.

The [Solana Foundation suite](../foundation/README.md) runs alongside
the existing 49 fixtures and Lean Core on the same push and pull request.
Its 90 upstream implementations have their own reports. Compare Rootbit
only on the signed subsets marked `paired`. The remaining upstream
observations are reference data.

The [private spill comparison](../PRIVATE_SPILLS.md) fixes the full
scalar profile and enables one extra compiler option. Run
`python -B -m scale.matrix.predicates --profiles --out ../report`.
In `private-spills.json` the same typed IR, signed transactions and
account oracles are used on both sides. Any single increase in ELF
size or case CU fails this comparison. Of 49 local images on the
initial run, 20 shrink and 29 retain their hashes. Among 278 cases,
55 successes and 31 rejections use less compute.

The same command produces `field-ranges.json` and `field-ranges.md` with
private spills enabled on both sides. It varies only `field_ranges`.
The [arithmetic checks and limits](../FIELD_RANGES.md) include a separate
linked comparison in `field-core.csv` against the same current compiler
with field ranges off. `current-core.csv` compares the latter against
the pinned pre-change executable. `init-dex.csv` records all three costs.

The matrix workflow also replays [the 23-selector integrated Core](https://github.com/SrMessiSOL/percolator-rootbit/blob/f751be7944f89d2f388af8ffc865ff0a96c91820/lean_core/INTEGRATED.md)
using this checkout of Rootbit. It keeps the historical subset in the
original ranking to preserve comparisons. The separate `integrated-core`
job checks the pinned ELF digests, 927 matcher cases and 84 consecutive
transactions. Ten separate transactions compare sparse slot placement,
credit on inactive legs and error precedence against Lean. Its artifact
separates oversized VM fixtures and includes
the linked binaries and per-case CU. The compiler at `1ad011a` reproduces
both historical hashes. The current compiler has separate fixed hashes
for its two builds. Each replays the full economic suites, including
initialization and sparse slot tests. A change to a pinned image requires
reviewing the changed build and updating the corresponding fixture.
The coverage here concerns one Core revision and its test responders.

The [arithmetic replay](EQUIVALENCE.md) is a separate comparison of
14 operations on matched success inputs. Each push regenerates the full
140,000 rows, checks the input digest, replays the Rootbit profiles and
compares archived per-case CU for the other implementations. The workflow
publishes `equivalence.json` and `equivalence.md` with the matrix.

A pull request requires the historical candidate for every row. Require
identical fixture identities, 278 local calls and 830 Lean Core histories,
with costs for each transaction and matching success and rejection totals.
Fail if any individual transaction uses more CU or any ELF grows. The job
uploads available reports on failure. An unavailable history or a change
to the measured inputs requires review before this check can pass.

The matrix contains exactly 50 distinct Rootbit workloads ordered by a
rough increase in source and state complexity. This order is a sampling
choice. It does not imply monotonic size or CU. Adapters are local
contracts with their own layouts. They exercise selected operations, not
the entire upstream applications. Inspect each oracle and upstream link
before generalizing.

| Rows | Observable contract |
|---|---|
| [1–20](SIMPLE.md) | Scalar and small account programs, narrowing, bounds and error precedence |
| [21–40](MEDIUM.md) | Balances, prices, batches, signed arithmetic, ring buffers and time policies |
| [41–49](ADVANCED.md) | Selected fees, governance, staking, lending, liquidity, order matching and portfolio operations |
| [50](https://github.com/SrMessiSOL/percolator-rootbit/tree/16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c/lean_core) | Percolator Lean Core, partial port with a signed differential replay against the pinned Lean ELF |

## Implementation coverage

The scope table in the reports lists the operation, case count, evidence
and exclusions for every measured workload. The current small and medium
contracts and protocol models comprise 39 local programs and 10 models
of externally specified operations. Each of those 49 fixtures has one
account. They exercise 278 signed cases per profile. The fiftieth row adds
830 exact matches from 869 histories. The public sample has 1,108 cases
per profile. This counts workloads, not complete implementations of 50
protocols. Rust V16 runs as a frozen historical job in its own artifact.

### Contract for row 50

* Require the pinned port, reference and control ELF. Run the unmodified
  checker with fresh test wallets. For the repeatable matrix, supply six
  public deterministic test wallets in a separate process. Keep both the
  reference and the independent state model in each replay.
* Compare the original Rootbit build with the build using compact scan,
  compact predicates, signed word lowering, delayed literal reuse and
  [checked word proofs](../WORD_PROOFS.md).
  Verify the scan alone on the same histories. Rank each Rootbit build
  against Lean only when the state, status, first error, rollback, fees,
  return data, application logs and transfers all match. Count signed
  transactions, including those with several instructions, once each.
* Keep 386 accepted cases and 444 matching rejections separate. Report
  14 read-only CPI and 22 absent-record differences without ranking them.
  Check three more unsupported trade scenarios separately with no CU
  scores. A changed discrepancy requires review, even if it disappears.
* Bind comparisons across pushes to the pinned sources, reference,
  ordered inputs, slot, account contents, permissions and signed bytes.
  Costs and candidate image bytes cannot define the input identity. The
  first transition from V16 can match at most 49 previously measured rows.
  Artifacts for V16 never supply a baseline for Lean.
  `INPUTS_SHA` also pins the ordered identities, groups and failure
  indices of all 866 measurements, including the error differences.
  Review the signed inputs and their state oracle before changing it.
* Separately vary the number of active positions from one to eight on
  a withdrawal, keeping eight slots and eight supplied markets. Compare
  forward and reversed key order at exact margin and one unit below it.
  Require the same model, error, fees, transfer and rollback checks.
  These 32 observations never add cases to the main workload.

The report shows positive CU differences for each operation group.
Replay the scalar control and then enable only word proofs. In the 32
withdrawal probes each active position saves 156 CU. At eight positions
the exact-margin cost falls from 7,158 to 5,910 CU against 6,215 for
Lean. With a one-unit shortfall it falls from 5,829 to 4,581 against
4,764. At one position with the match first, success costs 2,574 against
2,892. The result only covers these inputs at the tested compute limit.

An extra [ownership order](../ACCOUNT_PRECEDENCE.md) build requires
both programs to return the same first error on the 22 absent records.
It matches 852 of 869 histories. It retains 14 CPI differences and the
three unsupported trades. The option adds 1,904 bytes and 200 CU
across the 866 measured histories, including different errors. The
main matrix still uses the original ABI policy for comparability.

The extra-compute report groups signed matches by submitted instructions
and outcome. At this revision 101 cases cost more than Lean, totaling
19,352 CU of excess. Transactions with several instructions account for
4,764 of those CU. Do not assign their total cost to an individual handler.
Single-instruction histories for selectors 13 and 17 account for 8,118 CU.
The full JSON contains the higher-cost samples and worst label per group.

The workflow adds the following reports alongside the historical profiles.
These reports have their own denominators and content hashes.

| Report | What it tests | What remains open |
| --- | --- | --- |
| `predicates.md` | Isolates existing compact predicate lowering on the 49 local single-account programs with ranges, register allocation and compact math held fixed | Bundles, signed scalar representation changes and cross-program effects |
| `scalars.md` | Measures all eight [scalar configurations](../SCALAR_PROFILES.md) on the same 49 fixtures, with per-case costs in JSON | Linked multi-account programs and CPI |
| `v16-scalars.md` in the historical artifact | Frozen V16 at [2f77744](https://github.com/SrMessiSOL/percolator-rootbit/blob/2f77744dd54f8b11ef3b79c36e434d5adb8b5179/reports/ECONOMIC_CYCLE.md), 31 of 50 tags, archived Rust receipts and linked write inventory | Missing instructions and previously documented Rust differences |
| `packed.md` | [Rows 21 and 41](../CONSECUTIVE_STORES.md) over 2 and 4,096 records, with store bounds and [compact scan](../COMPACT_SCAN.md) switched independently | Other layouts, runtime-sized suffixes and joins |
| `token-transfer.md` | [TransferChecked](token_transfer.root) with four distinct roles against classic SPL Token in LiteSVM. Includes frozen accounts and pre-existing grants, exhaustion and rollback | Creating or revoking grants separately, repeated roles, native accounts, extensions, multisig and other instructions |
| `lean-scan.md` | Row 50 with fixed test wallets, scan, scalar, word and alternate ownership policies against Lean. [Separate linked profiles](LINKED_PROFILES.md) add selectors 19 and 26 | No CU ranking for the 39 control differences. The additional cases stay separate |
| `portable.md` | [Bounded loop exits](../PREFIX_LOOPS.md), [packed loads](../PACKED_LOADS.md), [wide arithmetic](../WIDE_RATIO.md) and [contiguous clears](../TAIL_ZERO.md) across 49 local programs | Only changed binaries need a fresh VM replay |
| `composed.md` | [Lending, swaps, staking and governance](COMPOSED.md) in one image with five selectors, signed rollback and a declared write contract | Synthetic balances, no token custody |
| `promises.md` | [Explicit obligations](PROMISES.md), source and ELF hashes, implementation and declaration sizes across all 50 rows | A conditional effect does not prove all three obligations |
| `promise-costs.md` | Recheck the same obligations after compacting predicates and replay identical transactions | Only rows with declarations, outside the scored profiles |
| `lean-promises.md` | [Trading promises](LEAN_PROMISES.md) and a fixed-price balance model | Sampled binary behavior and separate mathematical implication |
| `lean-init.md` | [InitDex](LEAN_INIT.md) acceptance scenarios including vault initialization and ordered CPI | Lean reference only, selector 0 remains open |
| `lean-scan.md`, additional histories | [Trading](LEAN_TRADING.md) with position adjustments, late rejection and independent market counts | Two markets supported, broader cases unscored |
| `effects.json` | [Source CLI](../EFFECTS_CLI.md) rebuild and exact-byte check for two independent handlers | Only the declared local effects |
| `lean-market.json` | [Public market closure](LEAN_MARKET.md) with a fixed recipient and explicit state guards | Separate from the scored coverage |
| `lending.md` | [Reserve and depositor histories](LENDING.md) including late rollback and a signed transaction size boundary | Synthetic ledger without token custody |
| `lean-close.md` | [Signer-bound close](LEAN_CLOSE.md), selector 19, isolated error-order control and 45 comparisons against Lean | See `lean-scan.md` for the extra linked image. Both stay outside the pinned count |
| `governance.md` | [Governance model](GOVERNANCE.md) with separate proposals, signed ballots and finalization | Local rules and write frames. No SPL Governance equivalence claim |
| `token-burn.md` | [Classic BurnChecked](BURN.md) with balance, supply, delegation and transaction rollback | Selected classic SPL cases only. No new matrix row |
| `lean.md` | [Percolator Lean Core](https://github.com/SrMessiSOL/percolator-rootbit/tree/16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c/lean_core) against its pinned [Lean reference](https://github.com/aeyakovenko/percolator-lean/tree/54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd) | Partial direct trade, five missing selectors, 36 differences in error codes and three additional trades rejected by Rootbit |

The Lean check runs the pinned port's original test suite using the
current compiler and a local reference ELF. It requires 386 successful
and 444 rejected histories with strict agreement as well as all 39
documented differences. A changed image or transcript requires reviewing
the pin. 17 of 23 selectors have support within the tested domain. One
more has a partial successful replay. These counts apply to the pinned
Core only. Changes to the upstream program require separate validation.

The four-account comparison checks the same instruction data and account
keys in separate banks. Each program owns its own copy of the data accounts.
It checks exact bytes, roles, fees, instruction error and rollback. It
reports all four build recipes, including the slower results. The
declarations-only control measures dispatch and account checks together
for a no-op. The transfer has additional validation and arithmetic.
Different dispatch orders can change which error comes first for malformed
messages outside this corpus.

Keep the 13 original inputs as a separate group. Expanding the same handler
to support five frozen-account cases and fourteen delegation cases added
work to the original path. With accounts first, the original inputs went
from 4,919 CU at [46f0330](https://github.com/SrMessiSOL/rootbit/commit/46f0330e19b8aac8d09fe3e0900dafe5579d49ea)
to 5,563 CU. Across all 32 cases, classic SPL Token uses fewer CU on all
11 successful transactions. Rootbit rejects the six frozen inputs more
cheaply. The sources implement different instruction sets.

The predicate experiment reuses the state and error oracles. It keeps
the historical snapshot intact. A smaller aggregate with even one slower
case or larger program fails after writing the diagnostic report.

## Reproduce

Start in a Rootbit checkout using Python 3.13 on Linux. Use a fresh
sibling directory for each pinned checkout. Keep it clean. All workloads
execute locally without a funded wallet or RPC.

~~~sh
python -m pip install --no-deps --only-binary=:all: --require-hashes -r tools/security/z3.lock -r tools/security/litesvm.lock
git clone https://github.com/SrMessiSOL/percolator-rootbit.git ../lean
git -C ../lean checkout --detach 16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c
python -B -m scale.matrix.run --lean ../lean --out ../report
python -B -m scale.matrix.lean --port ../lean --out ../report
python -B -m scale.matrix.predicates --profiles --out ../report
python -B -m scale.matrix.packed --out ../report
python -B -m scale.matrix.token_transfer --out ../report
~~~

To reproduce the separate historical control, use its own checkout.

~~~sh
git clone https://github.com/SrMessiSOL/percolator-rootbit.git ../port
git -C ../port checkout --detach 2f77744dd54f8b11ef3b79c36e434d5adb8b5179
mkdir -p ../history
python -B -m scale.matrix.percolator --port ../port --out ../history/v16.json --scalar-report ../history
~~~

### Which staking program is measured?

Row 30 measures an epoch calculation. Row 43 models a stake pool deposit.
The matrix peer job separately
rebuilds a Rust pilot and checks the 32-position program in
[collections](../collections/replay.py). The two six-route experiments
need external local fixtures. The CI tests their accounting model and
error rules without access to these fixtures. It does not run their full
VM histories. See [the reproduction instructions](../SCALAR_PROFILES.md).
None of these reports raises the 50-workload denominator.

Use `--only 1-20,38,47` to diagnose a subset. A partial report labels
its actual denominator. `--previous ../prior/snapshot.json` compares
the candidate with a previous candidate on identical fixture identities.
Use the root of a clean Git checkout for attribution. Local changes are
marked with `+local`. The V16 control is intentionally frozen at the
original ELF hash. Update the pinned port, review the oracle and renew
the control together if a future compiler changes the default bytes.

## Interpretation

1. For rows 1-49 compile the same inputs with compact arithmetic and
   register allocation enabled. Compare the unmodified control, typed
   ranges alone and typed ranges with word proofs. Retain the intermediate
   hashes, sizes and per-case savings in `matrix.json`. Row 50 uses
   the profile comparison above. Full ELF sizes include different sets
   of handlers. Avoid inferring equal functionality or deployment cost.
2. Require each signed transaction to have identical observables in both
   builds. Programs 1–49 also use independent Python oracles for complete
   state and first error, including total rollback. Row 50 replays the
   pinned Lean ELF. Separate public histories from historical snapshots,
   extra diagnostics and CU limit probes. Equal
   samples do not establish equivalence at every possible compute limit.
3. Mark a candidate improved only when at least one metric improves and
   neither size nor any sampled transaction regresses. The recommendation is
   advisory. It never selects compiler behavior by program name. A
   correctness failure, failed proof or missing row fails the job. The
   report keeps raw measurements visible for performance review.
4. Summarize by family so a large program cannot hide a regression in a
   small one. CU totals weight each recorded transaction once. They are
   neither production traffic estimates nor transaction fees. The JSON
   includes the input identities, per-case CU, separate median, nearest-rank
   p95 and maximum by outcome, and static sBPF instruction profiles.
   Direct frame loads and stores count instructions, not stack depth.
5. Read the [language survey](LANGUAGES.md) separately. A second live
   panel compares the eight existing untyped kernels with handwritten
   sBPF from the tracked listings, checking all 224 valid calls and 64
   negative controls per implementation. Every assembly CU value must
   match its archived control. These eight are an auxiliary calibration
   outside the 50. This comparison does not measure the new range pass.
   The 0.9 and 3.4 columns come from historical corpora. A blank entry
   means no matched measurement. They do not rank v4 against every tool.

## Reports on GitHub

[The workflow](../../.github/workflows/program-matrix.yml) runs on each
push, a pull request targeting develop or main, or a manual dispatch.
Find the program and language tables in the job summary. Download
`rootbit-50-<SHA>` for HTML, CSV, Markdown and detailed JSON. A successful
push also records a small snapshot. Pushes compare with the exact
pre-push SHA when available. Missing or changed data can display a dash
on these diagnostic runs. PRs require the exact base SHA, subject to the
explicit migration below. Restore missing evidence from a successful
push of that revision or review a newly pinned snapshot. The fresh
control-versus-candidate comparison remains independent of this lookup.
Reports never push commits.

### Historical baseline for the Lean migration

For a PR based on `49716e2324cba6de6d7d4d36b0e456d018923550`, row 50
changed from V16 to Lean Core. Use the full [consolidated snapshot](baseline.json)
from [push 52217890917](https://github.com/SrMessiSOL/rootbit/actions/runs/52217890917/artifacts/18017469956)
instead. The committed file preserves the 50 rows after artifact expiry.
[previous.py](previous.py) checks its SHA-256 and revision. Comparing it
with the [main snapshot](https://github.com/SrMessiSOL/rootbit/actions/runs/52118123572/artifacts/17978869691)
showed the same 49 local fixtures and 278 calls. Row 46 used 200 fewer
bytes and 52 fewer CU in total. All other local costs and sizes matched.
The full Lean row must also match the new baseline. No comparison uses
the CU of V16 as a target for Lean.

Reproduce the strict comparison from the repository root with the pinned
Lean port in `../lean` and a new output directory.

```sh
python -B -m scale.matrix.run --lean ../lean --out ../report \
  --previous scale/matrix/baseline.json \
  --previous-sha 91d1ab4a3323453bd887d97bff4ce52947aa7fe2 --fail-on-slower
```

### Reading the report

The two final columns compare each candidate transaction with its own
previous CU measurement. A positive count calls for review even when
the total fell. Inspect `prior_regressions` in matrix.json for the
individual labels and increases. The decision column always uses the
control compiled on the same revision. Older snapshots can recover
case costs from their matching full report when it is still available.
