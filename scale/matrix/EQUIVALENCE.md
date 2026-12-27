# Matched finance arithmetic

Can checked arithmetic recover the space and compute savings of the older
intrinsics while preserving observable errors? The source must first
produce the six words from the upstream oracle on the same 14 operations.
A lower mean alone cannot justify a compiler change. Keep worst-case costs,
losses and the input identity visible.

The [replay](equivalence.py) is separate from the 50 program matrix.
Its default smoke test takes cases 0 and 1 of each opcode, the first
synthetic and broad-domain successes. These 28 cases check the pipeline.
Use the full 140,000 cases to describe this workload.

## Reproduction

Use the matrix environment with solders 0.29.0. From the repository root
the offline command is `python -B -m scale.matrix.equivalence`. For the
full replay, follow the matrix workflow to fetch and verify
[generate.py](https://github.com/Lean-Client/lean-rattle/blob/d9db05979dbe443e50ad96aaa45c0f5a1b36365a/vectors/generate.py)
and [oracle.py](https://github.com/Lean-Client/lean-rattle/blob/d9db05979dbe443e50ad96aaa45c0f5a1b36365a/vectors/oracle.py)
in `../rattle/vectors`. Then run on Linux with LF output.

```sh
python -ISB compare/full.py ../rattle --v34 > ../full.csv
python -B -m scale.matrix.equivalence --vectors ../full.csv --out ../report
```

The input SHA-256 must match [the original manifest](../../compare/fused34.sha256).
The full run also verifies the embedded sample against the generated rows.
`equivalence.md` summarizes the run. `equivalence.json` includes both
source digests, ELF identities, per-operation counts, mean, median,
nearest-rank p95, maximum and largest paired CU increase.

## What was compared

- **Live calibration.** Rebuild the 3.4 fused program. Require the
  historical ELF digest and the exact CU value for every selected case.
  This checks the case mapping and one VM control.
- **Live v4.** Compile the [original source](../../compare/full.root) with
  compact math and register allocation. This source predates checked
  integers, so toggling typed ranges on it leaves the pass inactive.
- **Live checked pair.** Keep the dispatcher, guards and output assignments.
  Re-express the four legacy intrinsics as checked functions over u128
  products, floor, ceiling, strict quotients and fixed-point powers.
  Exponentiation squares and rounds each step for the 16-bit exponent.
  The two builds change only `typed_ranges`. The difference from legacy
  also includes the helper implementations and arithmetic semantics.
- **Historical peers.** Pair each run by opcode and case with the
  [3.4 CSV](../../compare/fused34.csv.gz). Use the single full Crust ELF.
  Preserve the [native layouts](../../suite/harness/src/bin/decisions.rs),
  including account headers for Anchor, TypeSOL and Quasar and instruction
  tags for the latter two. The [catalog](LANGUAGES.md) describes these
  builds, including their common ancestry. With a complete prepared
  [3.4 replay](../../compare/FUSED34.md), pass `--artifacts DIR` to run
  all 11 peers again. This path requires the pinned images and checks every
  CU against the archive. Missing files stop that run.

Each simulation starts with the original 48 bytes of 0xff under a single
writable account and receives ten little-endian u64 words. Check the full
output, owner, lamports, executable flag and absence of inner instructions.
Signature verification is off. The score excludes rejections,
deployment, token settlement, network timing and full protocols. For each
checked v4 profile, send five separate failing transactions and require
the expected custom error plus identical state after rollback. One case
underflows after the first vault result has already been written. These
controls cannot establish rejection equivalence for historical ports.

## First full replay

| Profile | ELF bytes | Mean CU | p95 CU | Maximum CU |
|---|---:|---:|---:|---:|
| Live v4 checked, ranges off | 59,488 | 1,182.919 | 4,089 | 25,238 |
| Live v4 checked, ranges on | 55,384 | 1,151.865 | 4,040 | 24,912 |
| Live v4 legacy syntax | 10,368 | 233.931 | 486 | 2,890 |
| Live 3.4 calibration | 8,840 | 147.563 | 391 | 806 |
| Archived Rust | 14,824 | 740.584 | 2,273 | 14,601 |
| Archived C | 15,792 | 749.876 | 2,269 | 14,733 |
| Archived Crust | 10,184 | 154.334 | 400 | 870 |

Ranges saved 4,104 bytes on the checked source. CU fell in 137,174 cases
and stayed level in 2,826. This checked implementation still used more
CU than Rust in 137,266 cases and more than Crust in all 140,000. The
gap between checked helpers and legacy intrinsics warrants a separate
experiment. Measure checked wide products, division, casts and fixed-point
rounding in isolation, then repeat across unrelated programs. Require
the same failure order and account effects before sharing or removing
checks. These data alone cannot attribute the gap to any one operation.
