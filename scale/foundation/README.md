# Solana Foundation program examples

Use [the pinned tree](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4)
as a separate upstream suite. Retain the historical 49 Rootbit fixtures
and the Lean Core workload with their existing IDs and baselines.

The [catalog](catalog.py) enumerates every tracked cdylib target and
assembly entry. Paths distinguish repeated library names, separate CPI
programs, and alternative implementations. There are 90 targets under
48 topic paths. The 36 Anchor, 17 native, 33 Pinocchio and 4 assembly
targets include variants of the same examples. Source counts do not
measure Rootbit compatibility.

## What runs

The [matrix](../../.github/workflows/program-matrix.yml) checks out a
clean pinned tree and builds each library separately. A combined Cargo
build can mix std and no_std features across programs. Original code is
unchanged. The upstream programs use platform-tools v1.58 or the upstream
assembler revision. Some workspaces lack a committed dependency lock.
Record image digests on each run and expect dependency resolution to vary.

Each ELF is loaded in two fresh LiteSVM banks with the same signed,
account-free instruction. Use a one-byte zero tag by default, or the
first recognized Anchor instruction discriminator. Report actual
acceptance, rejection or VM failure, first error, program address,
input bytes, fee, CU and hashes. Missing builds, missing invocation,
repeat mismatches and unexpected fee or program effects fail the job.
A consistent rejection or VM failure only documents that path.
It does not demonstrate a successful operation or protocol parity.

[Paired tests](PAIRS.md) independently check successful changes,
errors and rollback on selected instructions against Rootbit and a
model. Only these cases can count as differential evidence. No ratio
combines a prefix probe with a complete transaction.

## Reproduce

In a clean Ubuntu runner set `RUNNER_TEMP` to an empty directory, check
out the pinned repository as `../examples` and use the matrix Python
dependencies. Run once per group with separate output directories.

```bash
group=core  # core, anchor or asm
source scale/foundation/prepare.sh "$group"
python -B -m scale.foundation.run --source ../examples --build --group "$group" \
  --elf-dir ../elf --out "../report-$group"
python -B -m scale.foundation.paired --elf-dir ../elf --out ../report-core  # after core
```

Reports and per-crate logs are available as `foundation-<group>-<sha>`
GitHub Actions artifacts. Run without `--build` to replay existing images.
Always use a fresh checkout and fresh build outputs for the first run.
