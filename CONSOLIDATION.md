# Rootbit experimental integration

Use [the integration guide](INTEGRATION.md) and [first program](README.md#run-the-counter-from-the-experimental-checkout)
for `experiment/consolidate-language`. This branch keeps release defaults,
the RC1 version string and historical comparison inputs. No release, deployment
or change to `main` is part of this integration.

## Revision map

The follow-up in [#133](https://github.com/SrMessiSOL/rootbit/pull/133) starts at
`c316489`. It carries the public cleanup behavior from [#132](https://github.com/SrMessiSOL/rootbit/pull/132)
at `8b78fb60996ab2a9350a9756d59343a11396237d` without replacing the linked
verifier from #126. The two lines shared a bounded zero-fill implementation.
The integrated checker retains its fixed word views, checks the explicit
clear policy, and accepts a single ABI base on either side of ADD64.
See [the policy](scale/PUBLIC_BOUNTY.md) for the obligations of a program
author and [the technical response to #48 and #17](REVIEW48.md) for limits.

| Earlier review | Disposition on this line |
| --- | --- |
| #22 | Keep the historical design and analytics work on its branch. No change to analytics providers or deployment settings here. |
| #29 | Independent [read-only simulation options](V15.md) based on JoeStrangeQ's proposal. [Mocked transport](tests/test_devnet_request.py) exercises decoded byte limits, URL handling, local rejection and simulation errors. No validator compatibility claim. |
| #60 | Preserve the Rust counter overflow scenario in the [migration tests](tests/test_migration_review.py). A successful first write must roll back when the second addition overflows. The old translation experiment stays separate. |
| #73 | Exercise the proposed 81-byte credit line and reject both a truncated record and an 89-byte legacy shape. The test adds an explicit record signer and checks a single draw operation. No account conversion, compatibility promise or replacement compiler. |
| #4 and #27 | The [Ratum](interop/ratum/README.md) and [Crust](interop/crust/README.md) checks separate VM execution from symbolic checks and receipt comparisons. |

For the signed migration cases, install the pinned LiteSVM dependencies in
the [compatibility workflow](.github/workflows/interop.yml) and run
`python -B -m unittest discover -s tests -p 'test_migration_review.py' -v`.
These checks execute Rootbit ELF in LiteSVM. They do not reproduce an
external Rust compiler or establish Anchor error parity.

The baseline for the initial review is [#131](https://github.com/SrMessiSOL/rootbit/pull/131)
at `2ef03425c13421145b0fc24e2ad89785360d8352`. Its history contains the
reviewed heads of #99 through #131 except #126, including the side branches
integrated in #125. Ancestry records provenance. It does not imply every
option is enabled or that a PR was approved.

| Review range | Work in this tree | How to review it |
| --- | --- | --- |
| #99 through #115 | Scalar and wide arithmetic, frame reuse and comparison controls | [Build profiles](scale/matrix/BUILD_PROFILE.md) |
| #116 through #121, #123 and #124 | Fixed-account, key, loop and linked promise checks | [Promise contracts](scale/PROMISES.md) |
| #122 and #125 | Interoperability, generated clients, MCP and combined experiments | [RootScript](interop/rootscript/README.md) and [MCP](tools/agent/README.md) |
| #127 through #129 | Shared experimental source policy, signed Kit replays and exact-image checks | [Solana Kit](sdk/kit/README.md) and [certification](scale/PROFILE_PROMISES.md) |
| #130 and #131 | Escrow, vault, vesting, general PDA and CPI passes, and browser demo | [Custody contracts and limits](examples/custody/README.md) and [demo](apps/escrow/README.md) |
| [#126](https://github.com/SrMessiSOL/rootbit/pull/126) | Verifier changes imported from `449fcdc73f5f0ccf3df4e62d7eb32b5d712f568a` relative to `848fb2d7c97dba7594dff7a445a2cd56007ed5dc` | [Linked calls](scale/LINKED_PROMISE_COMPOSITION.md), [fixed extents](scale/PREFIX_TAIL_PROMISES.md), [word views](scale/PROMISE_WORD_VIEWS.md), [linear proof](scale/LINEAR_PROMISES.md) and [input partitions](scale/PROMISE_INPUT_PARTITIONS.md) |

The verifier delta is carried in the signed integration change. Its original
commits remain on the separate reference branch. The overlapping promise
entry point retains profile selection and byte comparison from #131. Both
CLI and MCP forward fixed region information to the same verifier. A
separate checkout still exercises the pinned #126 code. Both use Z3 and
share verifier logic. Keep [the reference](scale/PROFILE_PROMISES.md) available.

## What to require before advancing

* [Linked promise tests](.github/workflows/linked-promise-composition.yml)
  cover admitted and rejected inputs and changed policies. A wrong clear
  must refute the effect even when the ELF is unchanged.
* [Frozen program replay](.github/workflows/generalization-matrix.yml) compares
  the same 130 cases against #125 and #131. Require matching receipts, costs
  and images under those historical options. The [program matrix](.github/workflows/program-matrix.yml)
  separately covers 49 local workloads and a pinned Lean Core comparison.
* [Compiler, MCP and SDK](.github/workflows/sdk-proof-mcp.yml) check source,
  installed and packaged entry points. The old counter scaffold inherited
  a test for doubling 21. Its own tests now check increment, rejection and
  unchanged state. The six token templates require LiteSVM. See the
  [template instructions](V15.md) before choosing an example.
* [Regression and external compatibility](.github/workflows/interop.yml)
  and [browser checks](.github/workflows/browser.yml) provide independent
  execution evidence. Consult each run for scope, failures and exclusions.

The three custody policies still live in [the example checker](tools/custody/machine.py).
This integration does not expand the public verifier to arbitrary PDA or
CPI programs. The two-action escrow scaffold and the four-selector app
have different contracts. Operating on Devnet requires separate configuration.

## Historical review before a second 4.1 candidate

The remainder preserves the earlier #95 review. Its integration branch and
PR dispositions describe that review only. [#95](https://github.com/SrMessiSOL/rootbit/pull/95)
has since merged. The revision map above supersedes its branch instructions.

## Contract

Rootbit must keep the same default compiler and CLI policies while experiments
continue. A developer who omits the experimental flags must retain entry-time
writable checks, explicit group dispatch and ordinary per-read bounds. A
release must reject silent changes to these defaults before packaging.

The measured application has two independent choices. It can keep the
dedicated two-market handler or route those calls through a variable group.
It can validate transfer permissions at entry or let the VM enforce them
at the terminal CPI for the selected external transfer accounts. The latter
changes first errors. It requires its own ABI decision. Neither choice is
the linker's general code sharing switch.

* OnlyIf. Bind the matrix to the checked-out revision, the expected Lean
  build and the signed transaction and initial state of each control.
  Keep the release defaults locked on every run.
* Works. An unchanged product can still run research and report a hold.
  A request to qualify the combined experiment must fail on a hold.
  Eligibility only opens independent review.
* Effect. Record size, successful calls, rejections and per-history cost
  differences. Compare both dispatch routes with the same permissions.
  Include competing errors and rollback. Never change a compiler flag,
  sign a release or merge a branch as a side effect of a measurement.

The evidence assumes sufficient compute, the specified VM and pinned
inputs. It cannot establish total protocol support, general economic
equivalence or correct behavior for all compiler inputs.

Both entry images must independently report 852 exact matches and 14
read-only differences. Both terminal images must match all 866 supported
histories and bind each permission replay to its own entry image. Missing
observations invalidate a comparison. A working tree with edits may
produce research evidence tagged `+local` but cannot qualify a profile.

## Historical integration line for #95

Keep releases on approved `main` revisions. Use the signed
`experiment/linked-bounds` branch of [#95](https://github.com/SrMessiSOL/rootbit/pull/95)
for compiler integration until the owner changes that decision. At this
review the remote tip was `91d1ab4`. Eight signed commits through
`9c308c1` added the CPI and guard fixes, comparative controls and
experimental profiles. Keep the default settings, RC1 identity, published
binaries and historical controls pinned. No new release branch is needed.

The `develop` tip `1239d2d` and imported ancestor `756751e` share tree
`c8ba321304f436fde2de1a4b31a4a6c04be294da` despite different ancestry.
Check the tree again if either tip moves. Merging that history would
duplicate the import. Keep future features on short branches based on
the integration tip and reconcile signed changes there after review.

### Older proposals

This inventory records dependencies and scope at the reviewed heads.
It does not accept, close or independently reproduce any submission.

| PR | Head | Disposition |
| --- | --- | --- |
| #73 | `dc40326` | Retain the typed action tests for comparison. Review the proposed 89 to 81 byte credit layout change separately. |
| #62 | `1769d8b` | Keep the independent counter model pinned to `8a33acc`. Its base is #61. Recheck holdouts before drawing conclusions. |
| #61 | `a89560b` | Review the seven proposed RFCs and 31 cases as design input. Base `next` includes #60 and `55a8056`. |
| #60 | `d595204` | Keep migration fixtures and error differences for reference. Avoid importing a parallel compiler. |
| #29 | `6ef8a99` | Review the external devnet CLI change separately. A configurable packet limit alone cannot establish transaction version support. |
| #22 | `6f6d7b9` | Review the static site and analytics independently against the current site implementation. |

GitHub verified 36/36 commits in #95 at `91d1ab4` and 3/3 in #73.
The commits in #60, #61, #62 and #22 were unsigned. The key on #29
was unverified. Recheck new heads and signatures before integration.

## Reproduction and promotion

Use Python 3.13 with the pinned VM and solver. Use a clean
`percolator-rootbit` checkout at `16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c`
as `../lean`. Supply the full reviewed integration commit as
`EXPECTED_SHA`. Keep the output directory outside both working trees.
Run these commands sequentially on memory-constrained hosts.

```sh
export ROOTBIT_HOME="$PWD"
python -I -B tools/compiler_line.py --expect "$EXPECTED_SHA" --out ../compiler-line.json
bash tools/regressions.sh
python -B -m scale.matrix.run --lean ../lean --out ../report \
  --previous scale/matrix/baseline.json --previous-sha 91d1ab4a3323453bd887d97bff4ce52947aa7fe2 \
  --fail-on-slower
python -B -m scale.matrix.profile_review --out ../report --expect "$EXPECTED_SHA"
python -B -m scale.matrix.profile_review --out ../report --expect "$EXPECTED_SHA" --require-eligible
```

The pinned comparison covers 278 local cases and 830 exact Lean Core
matches. It checks individual costs and ELF sizes. The four-image
experiment has a different denominator and cannot replace these controls.
The first review reports regressions. The last command requests
qualification and exits unsuccessfully on any measured increase or
incomplete evidence. A manual matrix run with `qualify` selected must
first pass the full pinned matrix comparison, then the same eligibility
check. Passing can only open review. The [language principles](AGENTS.md)
still require independent usage, explicit assumptions and error ordering,
growth measurements, a review of the guarantees and an owner decision.

The first concurrent trial exhausted memory during the Core replay and
boundary tests. A schema mismatch also omitted the read-only count for
shared dispatch. Run the full producer and review together to check the
interface. Keep ordinary edited runs identifiable and exclude them from
qualification. Review the signed run and PR checks before cutting RC2.

### Findings on the working tree

The sequential trial at `9c308c1+local` reproduced all 1,108 ranked
case costs and all 50 sizes from `91d1ab4`. This is development evidence.
The matrix snapshot carries per-case costs and fixture digests. The
full report carries the source and ELF digests and the review records
the four image digests. See [the matrix driver](scale/matrix/run.py)
and [the linked build](scale/matrix/lean_profiles.py) for the options.

| Two-market dispatch | Transfer policy | ELF bytes | Exact / 866 | Success CU | Rejection CU |
| --- | --- | ---: | ---: | ---: | ---: |
| Fixed | Entry | 158,672 | 852 | 955,548 | 341,632 |
| Shared | Entry | 147,024 | 852 | 1,013,753 | 365,250 |
| Fixed | Terminal | 158,480 | 866 | 955,104 | 358,684 |
| Shared | Terminal | 146,832 | 866 | 1,013,309 | 382,302 |

Keep both choices experimental. At equal permissions the shared route
cost more in 38 histories. Changing permissions alone increased costs
on 14 read-only rejections and changed the first observable error.
Together they saved 11,840 bytes but raised costs in 52 histories,
by up to 5,384 CU. The three unsupported trades remain outside this
comparison. A narrower binary does not establish a faster program.
