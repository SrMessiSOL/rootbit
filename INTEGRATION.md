# One compiler for Rootbit experiments

While [draft #95](https://github.com/SrMessiSOL/rootbit/pull/95) is open,
`experiment/linked-bounds` is the integration branch. Use its signed tip
for new compiler work. Keep published releases, deployment controls and
the historical Rust v16 comparison pinned to their original revisions.
Integration into main still requires checks, independent review and an
explicit owner decision.

## Where to work

| Area | Current location | Evidence |
| --- | --- | --- |
| Language, code generation and verification | [rb](rb/) | [Compiler tests](tests/) |
| Staking and scalar comparisons | [Scalar profiles](scale/SCALAR_PROFILES.md) | [Migration oracle](tests/test_signed_word.py) |
| Foundation behavior | [Paired matrix](scale/foundation/README.md) | Per-path JSON, ELF hashes, signed cases and exclusions |
| Earlier Foundation experiments | [Original inputs](experiments/solana-examples/) | Historical results through `dc3bf6d` and a fresh compile-only replay |
| 49 workloads and Lean Core | [Matrix](scale/matrix/) | [Pinned Core comparisons](scale/FIELD_RANGES.md) |

Use one source for a new handler and import its fixtures into comparisons.
Keep application code in the corresponding application repository. Pass
the absolute path of the selected compiler checkout as `ROOTBIT_HOME`
when running the external Lean harness. If a script imports `rb` directly,
start it from this checkout or explicitly select this checkout on its
module path. Confirm the module location before collecting results.

## Integrating a change

1. Fetch the integration branch and record its full commit. Check for
   local edits and coordinate overlapping files. For parallel work,
   fork a short-lived task branch from the same commit.
2. Write the behavior and assumptions, exercise an independent program
   and check both success and rejection. Preserve exact errors, effects,
   permissions and rollback. Track any deliberate ABI difference explicitly.
3. Bring the signed changes together on the integration branch. Keep
   compatible improvements in the common emitter. Rebuild generated files
   once from the combined sources and retest. Preserve the original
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

## Decisions at consolidation

- `015987d` supplies the linked checks, structured CPI policy, checked
  arithmetic and the current Foundation inventory. The [signed scalar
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
