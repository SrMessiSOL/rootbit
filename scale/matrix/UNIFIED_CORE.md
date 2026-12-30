# Integrated Core under one compiler revision

The same 23 selectors, ordered accounts and checked source declarations
must commit or reject exactly as before. Preserve the first error, signed
message, account changes, fees, calls and rollback. Keep the independent
linked checks of account reads and writes, including both closing paths.
Changing optimization settings must never require a different application.

Run the [Core workflow](../../.github/workflows/scalar-core.yml) on the
pull request head. It pins the external programs, old compiler and virtual
machine. The harness and candidate compiler share one checkout. The original
comparison at 5ed6346e failed the pointer-reload check. Require the exact
[corrected scalar image](https://github.com/SrMessiSOL/rootbit/actions/runs/52786354141/job/163387998007)
from 908a2d18 before comparing the combined options.

1. Rebuild the two historical images with the original compiler and the
   current and field-range controls with the candidate compiler.
2. Reproduce the scalar-only change against the current control.
3. Against that scalar image, enable field ranges, word quotients, word
   compaction and private frame registers together. The prefix division
   experiment is an alternative to word quotients. Fixed layout and result
   words target standalone programs and cannot be set on dispatch bundles.
4. Require the same observations, no additional bytes and no individual
   CU regressions at each step. The artifact keeps input hashes, candidate
   images, per-case costs and deterministic InitDex digests for both steps.

Each profile replays the same 1,117 cases. Do not add counts across
profiles or count overlapping economic and sparse-slot checks twice.
Wire size is unreported for InitDex and oversized legacy messages are
VM observations only. The continuous history has 84 transactions with
three expected rollbacks. These comparisons cover the pinned Lean Core
subset. They do not establish full protocol equivalence or prove every
possible execution.
