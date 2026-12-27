# Rootbit v4 · program matrix

Which improvements hold across workloads as complexity increases? A small
program should keep its existing strengths. Adding a new protocol must
never require its name, constants or ABI in the optimizer.

The [arithmetic replay](EQUIVALENCE.md) is a separate comparison of
14 operations on matched success inputs. Each push regenerates the full
140,000 rows, checks the input digest, replays the Rootbit profiles and
compares archived per-case CU for the other implementations. The workflow
publishes `equivalence.json` and `equivalence.md` with the matrix.

Pull requests fail after publishing the comparison data locally if a
matched public case consumes more CU than its previous candidate.
Only identical fixtures with archived per-case costs participate.
New or changed inputs and unavailable snapshots remain unscored.
The workflow uploads the report on failure for diagnosis.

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
| [50](https://github.com/SrMessiSOL/percolator-rootbit/blob/2f77744dd54f8b11ef3b79c36e434d5adb8b5179/reports/ECONOMIC_CYCLE.md) | Frozen Percolator V16 port, 31 of 50 dispatch tags, multiple accounts, CPI and recovery |

## Implementation coverage

The scope table in the reports lists the operation, case count, evidence
and exclusions for every measured workload. The current small and medium
contracts and protocol models comprise 39 local programs and 10 models
of externally specified operations. Each of those 49 fixtures has one
account. They exercise 278 signed cases per profile. The fiftieth row is
the frozen V16 economic replay. A green matrix does not establish that
50 protocols were fully implemented.

The workflow adds the following reports alongside the historical profiles.
These reports have their own denominators and content hashes.

| Report | What it tests | What remains open |
| --- | --- | --- |
| `predicates.md` | Isolates existing compact predicate lowering on the 49 local single-account programs with ranges, register allocation and compact math held fixed | Bundles, signed scalar representation changes and cross-program effects |
| `scalars.md` | Measures all eight [scalar configurations](../SCALAR_PROFILES.md) on the same 49 fixtures, with per-case costs in JSON | Linked multi-account programs and CPI |
| `v16-scalars.md` | Compares the three options together against the same range-enabled V16 build and checks the linked write inventory | Other function combinations, missing instructions, previously documented Rust differences |
| `packed.md` | [Rows 21 and 41](../CONSECUTIVE_STORES.md) over 2 and 4,096 records, with store bounds and [compact scan](../COMPACT_SCAN.md) switched independently | Other layouts, runtime-sized suffixes and joins |
| `token-transfer.md` | [TransferChecked](token_transfer.root) with four distinct roles against classic SPL Token in LiteSVM. Includes frozen accounts and pre-existing grants, exhaustion and rollback | Creating or revoking grants separately, repeated roles, native accounts, extensions, multisig and other instructions |
| `lean-scan.md` | Control and compact scan on the pinned port. Check identical handler bytes for scan alone. Independently link the combined scalar build and check its memory inventory, per-history CU and known gaps | No CU ranking for the three unsupported trades. No additional selectors |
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
sibling directory for the port. Keep it clean. All workloads execute
locally without a wallet or RPC.

~~~sh
python -m pip install --no-deps --only-binary=:all: --require-hashes -r tools/security/z3.lock -r tools/security/litesvm.lock
git clone https://github.com/SrMessiSOL/percolator-rootbit.git ../port
git -C ../port checkout --detach 2f77744dd54f8b11ef3b79c36e434d5adb8b5179
python -B -m scale.matrix.run --port ../port --out ../report --scalar-profiles
python -B -m scale.matrix.predicates --profiles --out ../report
git clone https://github.com/SrMessiSOL/percolator-rootbit.git ../lean
git -C ../lean checkout --detach 16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c
python -B -m scale.matrix.lean --port ../lean --out ../report
python -I -B scale/matrix/lean_scan.py --port ../lean --out ../report --scalars
python -B -m scale.matrix.packed --out ../report
python -B -m scale.matrix.token_transfer --out ../report
~~~

### Which staking program is measured?

Row 30 measures an epoch calculation. The matrix peer job separately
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

1. Compile the same inputs with compact arithmetic and register allocation
   enabled. Change only `typed_ranges`. Row 50 keeps the complete pinned
   linking recipe, including outlining. Inspect both linked images. Check
   actual loader-v3 deployment and activation with exact capacity under
   LiteSVM, separately from execution costs. The Rust loader column is a
   historical reference from the same port revision.
2. Require each signed transaction to have identical observables in both
   builds. Programs 1–49 also use independent Python oracles for complete
   state and first error, including total rollback. The port replays its
   own historical Rust receipt hashes. Separate public histories from
   historical snapshots, extra diagnostics and CU limit probes. Equal
   samples do not establish equivalence at every possible compute limit.
3. Mark a candidate improved only when at least one metric improves and
   neither size nor any sampled transaction regresses. A slower auxiliary
   V16 control also retains the original policy. The recommendation is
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
push also records a small snapshot. The next push compares with the exact
pre-push SHA, or with the base SHA for a PR. First runs, expired artifacts,
missing permissions and changed fixtures display a dash. The fresh
control-versus-candidate comparison is always independent of that lookup.
Retention follows the repository settings. Reports never push commits.

The two final columns compare each candidate transaction with its own
previous CU measurement. A positive count calls for review even when
the total fell. Inspect `prior_regressions` in matrix.json for the
individual labels and increases. The decision column always uses the
control compiled on the same revision. Older snapshots can recover
case costs from their matching full report when it is still available.
