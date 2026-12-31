# Integrating Rootbit experiments

For the installed CLI, start at [Developer Preview](PREVIEW.md). The
wheel carries the checkout revision. The first counter uses the same
experimental build profile as the CLI and MCP. Its ELF is compared across
installations and replayed in [LiteSVM](tools/preview/counter_replay.py).
The [Crust pilot](interop/crust/README.md) exports a separate 35-case
fixture for independent execution using a fixed vault image.

Use [`experiment/consolidate-language`](https://github.com/SrMessiSOL/rootbit/tree/experiment/consolidate-language)
for this round of compiler and application work. Its signed integration
commit builds on [#131](https://github.com/SrMessiSOL/rootbit/pull/131)
at `2ef0342` and brings in verifier work from
[#126](https://github.com/SrMessiSOL/rootbit/pull/126) at `449fcdc`.
The follow-up carries [#132](https://github.com/SrMessiSOL/rootbit/pull/132)
from `8b78fb6` and includes [Ratum](interop/ratum/README.md),
[Crust](interop/crust/README.md) and [migration cases](tests/test_migration_review.py).
See the [consolidation record](CONSOLIDATION.md) for the ancestry and
the [first program](README.md#run-the-counter-from-the-experimental-checkout)
for checkout and CLI commands.

This work leaves [`main`](https://github.com/SrMessiSOL/rootbit/tree/main)
at the [4.1 RC1 source candidate](RC1.md) and the
[published compiler](https://github.com/SrMessiSOL/rootbit-tools/releases/tag/v4.0.0)
at v4.0.0. The experiment also reports `4.1.0-rc.1`. Identify it by full
commit and build manifest. Promotion requires review and a separate
owner decision. Keep deployment controls and the historical Rust v16
comparison pinned to their original revisions.

## Where to work

| Area | Current location | Evidence |
| --- | --- | --- |
| Language, code generation and verification | [rb](rb/) | [Compiler tests](tests/) |
| Exact ELF certification | [Promise checker](scale/PROMISES.md) | [Experimental image checks and verifier comparison](scale/PROFILE_PROMISES.md) |
| CLI and MCP | [Shared profile](scale/matrix/BUILD_PROFILE.md) | [Tool contracts and stdio tests](tools/agent/README.md) |
| TypeScript and Solana Kit | [SDK](sdk/README.md) | [Kit signing and RootScript replay](sdk/kit/README.md) |
| Escrow, vault and vesting | [Custody handlers](examples/custody/README.md) | [Linked checks and signed execution](tools/custody/check.py) |
| Browser escrow | [Demo and devnet boundaries](apps/escrow/README.md) | [Browser transactions replayed in LiteSVM](tools/custody/browser_replay.py) |
| Staking and scalar comparisons | [Scalar profiles](scale/SCALAR_PROFILES.md) | [Migration oracle](tests/test_signed_word.py) |
| Foundation behavior | [Paired matrix](scale/foundation/README.md) | Per-path JSON, ELF hashes, signed cases and exclusions |
| Earlier Foundation experiments | [Original inputs](experiments/solana-examples/) | Historical results through `dc3bf6d` and a fresh compile-only replay |
| 49 workloads and Lean Core | [Matrix](scale/matrix/) | [Pinned Core comparisons](scale/FIELD_RANGES.md) |

Use one source for a new handler and import its fixtures into comparisons.
The escrow demo consumes clients generated from the custody handlers.
Keep external applications in their own repositories. Pass
the absolute path of the selected compiler checkout as `ROOTBIT_HOME`
when running the external Lean harness. If a script imports `rb` directly,
start it from this checkout or explicitly select this checkout on its
module path. Confirm the module location before collecting results.

## Compare the same build

For a standalone source, select `--profile experimental` in the CLI and
pass `"profile": "experimental"` to the corresponding MCP tools. Compare
the build manifests, including the IR, ELF and ABI digests where available.
An ELF digest identifies an image. A certificate must also state its
assumptions, entry point and property.

For linked programs, supply the same selector-to-source mapping to
`rootbit bundle` and `rootbit_bundle`. Compare the linked ELF and each
handler's ABI and TypeScript hashes. The [custody guide](examples/custody/README.md#build-and-reproduce-in-actions)
shows how to check the existing ELF with `--against`. The browser demo
uses the four escrow selectors. The historical `template escrow` has its
own account layout, PDA seeds and instruction format.

## Integrating a change

1. Fetch the integration branch and record its full commit. Check for
   local edits and coordinate overlapping files. For parallel work,
   fork a short-lived task branch from the same commit.
2. Write the behavior and assumptions, exercise an independent program
   and check both success and rejection. Preserve exact errors, effects,
   permissions and rollback. Track any deliberate ABI difference explicitly.
3. Bring the signed changes together on the integration branch. Keep
   compatible improvements in the common emitter. Regenerate clients and
   run the checks in [GitHub Actions](https://github.com/SrMessiSOL/rootbit/actions/workflows/sdk-proof-mcp.yml?query=branch%3Aexperiment%2Fconsolidate-language)
   against the combined sources. Preserve the original
   evidence and label the commit behind any measured claim.
4. Check both branch and PR runs. An automatic PR test merge can have
   a different commit from the branch. Compare the recorded compiler tree
   and workload inputs before comparing costs. A green experiment alone
   cannot promote a compiler option or authorize a release.

## Reproducing the compiler identity

Supply the expected full SHA from the branch or the CI run independently
of the local checkout. The command fails for another revision, modified
compiler or example files, imports from a second checkout, missing inputs
or a different second build.

```sh
python -I -B tools/compiler_line.py --expect "$EXPECTED_SHA" --out ../compiler-line.json
```

The report records the Git commit, compiler and example tree IDs,
source hashes, compile profile and ELF hashes. It compiles each original
Rootbit input twice. It does not execute upstream applications. Use
the matrix reports from the same run for fees, CU and effects.
The 49 models, the Core subset, the historical topic catalog and the
90 Foundation executables overlap and must remain separate.

## Historical integration decisions

The earlier [#95](https://github.com/SrMessiSOL/rootbit/pull/95)
integration used `experiment/linked-bounds`. The following decisions
describe that comparison and its original inputs.

- `015987d` supplies the linked checks, structured CPI policy, checked
  arithmetic and the Foundation inventory at that revision. The [signed scalar
  experiment](https://github.com/SrMessiSOL/rootbit/pull/97) replaces the
  earlier #96 revision. Keep the independently selectable passes already
  on this line, including literal reuse after outlining. Import the
  486-case behavioral check. Do not restore the obsolete combined switch.
- `dc3bf6d` supplies the original Foundation examples, fixed CPI data,
  account transitions and the experiments behind them. Use the stricter
  [allocation and retirement checks](scale/CPI_TRANSITIONS.md). Preserve
  the newer owner-bound invocations and explicit signing semantics.
  Historical reports and Cargo locks stay with their source experiments.
- [Compact CPI frames](scale/COMPACT_CPI.md), [supplied bump validation](scale/INLINE_BUMP.md)
  and [account scanning](scale/foundation/PAIRS.md) remain opt-in.
  [Writability after guards](scale/foundation/EXTRA.md) selects a distinct
  first-error policy for an explicit ABI. It is never a size optimization.
  The [promotion criteria](scale/foundation/PAIRS.md#when-an-option-merits-review)
  require evidence beyond these examples.
