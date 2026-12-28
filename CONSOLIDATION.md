# Consolidation before a second 4.1 candidate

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

## One integration line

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
