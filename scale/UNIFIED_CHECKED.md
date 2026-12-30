# Single experimental compiler for checked Solana programs

The same program, accounts and signed inputs must preserve the first
failure, instruction index, returned data, CPI observations, fees, committed
state and rollback under the applicable oracle. For example, a developer
still writes `item.cash = cash - amount` and a checked `mul_div_floor`.
Keep the language, ABI and default compiler unchanged. The trial is about
how existing checked source compiles.

## Integration manifest

The signed #112 line contains #99–101, #105 and #109–112. This candidate
also includes the following branches. Their old workflow runs and controls
remain available at the named revisions.

| PR | Revision | Integrated work |
|---|---|---|
| #102 | 47060d0 | Four dependency environments, profile comparisons and rebuilt Rust and Lean peers |
| #103 | ea230a0 | Pinned Core history and signed matcher comparison |
| #104 | 908a2d1 | Keep explicit account-base reloads needed at control-flow joins |
| #106 | f5f8bf6 | Keep a fixed account displacement across one bounded native loop only if invariant |
| #107 | cbd4d88 | Promote eligible delayed output words after layout folding |
| #108 | 72c8d2a | Reproducible division profiler used by the reserve harness |

Source changes are combined once. Historical experiment workflows for
individual reload, loop and result-word PRs are superseded by the suite
below. Rebuild the manifest and browser archive from the combined tree.

## GitHub Actions

Open a draft against `experiment/frame-registers`. The three workflows
select the exact PR head. Dependencies, compiler references, source inputs
and peer toolchains are pinned in the individual workflows. Re-run on one
revision and retain the JSON, CSV and ELF artifacts.

* [Checked compiler](../.github/workflows/checked-compiler.yml) rebuilds the
  49-program matrix with the #112 options and then enables result words.
  Compare all individual receipts against the control, including failed
  inputs. Report the two small direct-ABI peers and two native-loop programs
  separately. A deliberately incorrect store must fail the independent
  oracle. Existing direct-ABI peer controls keep their own profiles.
* [Arithmetic and reserve](../.github/workflows/quotient-prefix.yml) runs
  full regression, fixture and packaging checks, signed vault, payout,
  ratio and lending cases, and the historical #108 profiler. New images
  use the head compiler. The early ledger reference is rebuilt separately.
* [Core](matrix/UNIFIED_CORE.md) keeps its pinned port and reference
  images. Require the corrected scalar profile first. Recheck the linked
  images and compare the additional compatible options with that control.

Fixed layout and final result promotion apply to standalone compilation.
Dispatch has its own account and relocation rules. Do not inject standalone
options into it, or select a policy by program name. The word-division and
skipped-prefix trials are alternatives. The comparison retains the
historical prefix build rather than silently stacking the two.

These are finite VM measurements and selected linked checks. They do not
prove all possible program behavior or introduce a new release.
