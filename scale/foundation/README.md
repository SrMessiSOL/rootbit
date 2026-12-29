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

The [matched validation replay](parity/README.md) compares two Pinocchio
programs before and after applying the checks used by their Rootbit
handlers. It keeps the 30 measured cases separate from 33 policy checks.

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

The [first run](https://github.com/SrMessiSOL/rootbit/actions/runs/52197535684)
recorded four acceptances (the hello programs), 85 rejections and one VM
failure for this exact probe. A change in outcome class now fails CI,
including a change from failure to success, pending review. Fees, CU and
error details are recorded for each fresh build. They are compared between
replays of that build, without assuming identical cost across toolchains.

Keep a short input and a valid input separate. In the
`processing-instructions` examples the one-byte Pinocchio probe cannot
encode the fixed eight-byte name and four-byte height. The next tests
send the full payload on both sides of the height threshold (5 and 6)
and verify the corresponding log. Native Rust uses a length-prefixed
string, while Anchor also prepends its instruction discriminator.

[Paired tests](PAIRS.md) independently check successful changes,
errors and rollback on selected instructions against Rootbit and a
model. The suite covers subsets of 17 upstream targets. Its 140 matching
cases, 14 retained differences, 46 additional policy probes and overlapping
CreateAccount and Hand sweeps are reported separately. [Log tests](LOGS.md)
exercise nine more targets with 36 exact Park traces, 36 exact Carnival traces and five greetings
with equivalent IDs in different formats. [Transfers and Anchor accounts](EXTRA.md)
add five paths. [Token-2022](TOKEN22.md) adds two direct ABI comparisons
and three extension programs with adapted workflows. [Profile and transfer
operations](transition.md) add twenty signed ABI subsets. [Timelock cancellation](cancel.md)
and [escrow refunds](refund.md) add five adapted workflows. Across the 90 targets,
44 have a signed ABI subset, nine have log comparisons, eight have adapted
workflows and 29 remain reference only. A prefix probe counts only as a probe.
These are executable counts, not a percentage of instructions ported.

## Reproduce

In a clean Ubuntu runner set `RUNNER_TEMP` to an empty directory, check
out the pinned repository as `../examples` and use the matrix Python
dependencies. Run once per group with separate output directories.

```bash
group=core  # core, anchor or asm
source scale/foundation/prepare.sh "$group"
python -B -m scale.foundation.run --source ../examples --build --group "$group" \
  --elf-dir ../elf --out "../report-$group"
# After core
python -B -m scale.foundation.pda_cost --elf-dir ../elf --out ../report-core \
  --inventory ../report-core/foundation.json
python -B -m scale.foundation.paired --elf-dir ../elf --out ../report-core \
  --inventory ../report-core/foundation.json --sweep
python -B -m scale.foundation.profiles --elf-dir ../elf --out ../report-core \
  --inventory ../report-core/foundation.json --baseline ../report-core/foundation-pairs.json
# After core and anchor, once for each group
python -B -m scale.foundation.logs --group "$group" --elf-dir ../elf \
  --inventory "../report-$group/foundation.json" --out "../report-$group"
python -B -m scale.foundation.extra --group "$group" --elf-dir ../elf \
  --inventory "../report-$group/foundation.json" --out "../report-$group"
python -B -m scale.foundation.token22 --group "$group" --elf-dir ../elf \
  --inventory "../report-$group/foundation.json" --out "../report-$group"
for suite in transition cancel refund; do
  python -B -m "scale.foundation.$suite" --group "$group" --elf-dir ../elf \
    --inventory "../report-$group/foundation.json" --out "../report-$group"
done
# For each group, including asm
python -B -m scale.foundation.coverage --group "$group" --out "../report-$group"
```

Reports and per-crate logs are available as `foundation-<group>-<sha>`
GitHub Actions artifacts. Run without `--build` to replay existing images.
Always use a fresh checkout and fresh build outputs for the first run.
