# Signed Foundation comparisons

The [reference tree](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics)
contains separate Native and Pinocchio implementations. The first six original
program paths share three small behavior specifications. The counter uses
one Rootbit image twice. The table counts each comparison separately.

| Example | Who may succeed and when | Expected effect | Cases per variant |
| --- | --- | --- | ---: |
| Counter | Anyone with a program-owned writable eight-byte counter, tag 0 and room for the increment | Increment the little-endian u64 exactly once per instruction. A missing account returns NotEnoughAccountKeys. A later missing account undoes earlier increments. | 5 |
| Checking accounts | Four distinct read-only roles, zero funds in the new role, positive funds and matching owner in the existing role, and the System Program key. Only Pinocchio requires the first role to sign. | All accounts stay unchanged. If the new role is already funded and the existing role is empty, AccountAlreadyInitialized takes precedence. | 8 |
| Lever | Anyone with an initialized writable single-byte boolean and a one-byte UTF-8 name | Toggle the stored bit. Invalid UTF-8 returns InvalidInstructionData, rolling back the transaction even after a prior toggle. | 5 |

For validation the instruction data is a single zero byte. The fixture
uses an explicit owner key matching the local program ID. Changing the ID
requires rebuilding the validation fixtures. For the lever, Native encodes
the name length as a four-byte little-endian integer and Pinocchio takes
the switch selector 1 followed by the name. These cases call the lever
directly. They do not exercise the hand program, CPI, creation or rent.
All roles and test keys are synthetic.

The [replay](paired.py) uses separate LiteSVM instances, deterministic
signatures and identical transaction bytes within each pair. Both sides
must satisfy an independent expected result, including the precise failing
instruction index, error, complete account objects for the application
roles, fee-payer balance and no CPI. Rootbit and upstream must agree on
fees. The harness records CU and ELF sizes separately. These values
include differences in logging, account guards and feature coverage.
Logs, malformed layouts, aliasing, overflow and other combinations of
simultaneous errors are outside these claims. This does not establish a
full port or a general speed comparison.

## Additional comparisons

| Behavior | Upstream paths | Matching success | Matching rejection | Pinned differences |
| --- | ---: | ---: | ---: | ---: |
| Counter, checking accounts and lever | 6 | 15 | 21 | 0 |
| [PDA creation and increment](PDA.md) | 2 | 12 | 6 | 6 |
| [Classic token transfers and Token-2022 guard](TOKENS.md) | 3 | 13 | 16 | 0 |
| [System account creation](SYSTEM.md) | 2 | 16 | 6 | 8 |
| [Hand invoking the original Lever](HAND.md) | 2 | 8 | 6 | 0 |
| [Rent vault debit](VAULT.md) | 2 | 15 | 6 | 0 |
| **Total** | **17** | **79** | **61** | **14** |

These are scoped behaviors, with 127 observed inner instructions per side
across the matching cases. Identical transactions can appear with different
initial states or implementations. Logs and full instruction coverage
remain outside the comparison. Fourteen cases differ in first error with
unchanged application accounts. Rootbit checks permissions and PDA identity
before an invocation. The VM can instead reject an attempted escalation
inside the original call. Keep the earlier validation and record the exact
error and runtime diagnostic. The previous missing token destination case
now succeeds on both sides and includes a separate late rollback test.

The runner pins 46 additional policy probes, including combined faults
and repeated keys. Nine agree and 37 have different errors. The 14 original
and 46 additional observations all run when the full inventory is supplied.
Any change requires review. None contribute matches or CU to the main table.
The [eight logging programs](LOGS.md) form a separate comparison.

The counter, lever and PDA increment use linked direct-field checks on
the same image passed to the VM. The report records selectors, account,
offset, width and store PCs. A change to the expected width or the actual
destination offset [fails verification](../../tests/test_foundation_evidence.py).
Counts include repeated binaries across implementations. The checks cover
neither callee writes inside System and SPL nor full program semantics.

## Reproduce

Place each reference ELF under its source directory path with the suffix
`.so`, for example `$ELFS/basics/counter/native/program.so` and
`$ELFS/basics/cross-program-invocation/pinocchio/programs/lever.so`.

```sh
python -B -m scale.foundation.paired --elf-dir "$ELFS" --out "$REPORT"
```

A missing ELF fails the command. With `--allow-missing`, only cases with
a supplied ELF can become `paired`. Omitting `--elf-dir` runs the Rootbit
models alone. These rows remain `model-only` with no upstream measurements.
An unexpected mismatch with a supplied program always fails. Use fresh output directories.
In CI, `--inventory` binds ELF sizes and hashes to the preceding pinned
build including the Lever dependency of each Hand caller. `--sweep` also
tests the full three-signature CreateAccount length range and all one-byte
Hand names separately from the matching cases. See [build steps](README.md).
The outputs are `foundation-pairs.md` and `foundation-pairs.json`.

## Evaluating bundle options

The [profile comparison](profiles.py) repeats the pairs and exclusions
under `compact_scan`, `packed_loads`, [inline bump validation](../INLINE_BUMP.md)
and combined options. Selector-free programs
stay fixed. Each build independently verifies its linked direct stores.
The path, upstream image, write shape, fees, outcomes and transaction
identity must stay fixed. The report shows size and CU changes against
the baseline Rootbit build. Higher costs remain visible at case level.
Agreement on these inputs alone cannot justify a change in defaults.

### Reproducing the comparison

The workflow runs the paired suite first. A second process must rebuild
the same baseline, including both ELF hashes, linked fields, transaction
hashes, exact costs and excluded outcomes. Pass `--baseline` as in the
[replay commands](README.md). Separate sweeps are outside this check.
A fresh interpreter then rebuilds and replays all candidate profiles
in reverse order. Require the same SHA-256 over the ordered option
names, pinned commit and complete candidate observations, including
the excluded probes. Missing candidates or changed results fail the
run. The profile report records the input report and inventory hashes
and each reproduced candidate digest. A standalone run without a
baseline cannot qualify for broader review. Both runs use the same
code and inputs, so reproducibility alone cannot establish correctness.

At [7d6f4d9](https://github.com/SrMessiSOL/rootbit/actions/runs/52207582670/job/161443571509)
the 17 Rootbit images matched local hashes. The peer images differed.
Against the CI builds, Rootbit used fewer CU in 120 of 140 cases and more
in 20. Against the local builds the split was 122 and 18. The two reversals
were Pinocchio rejections after earlier work. PDA increment rollback used
141 CU against 120 in CI and 145 locally. A late missing System account on
vault debit used 1,815 CU against 1,812 in CI and 1,862 locally. The effect
of changing only Rootbit bundle options was consistent across both runs.
With both options 103 cases cost less, 37 tied, and 13 paths shrank.

### When an option merits review

Require an independent baseline replay, no increase in any ELF or case
cost, and a measurable gain in at least two distinct example topics.
Count variants of the same topic once. Check excluded probes for regressions
without adding them to the matched counts. A gain on one input cannot
cancel a higher cost on another. The [tests](../../tests/test_foundation_evidence.py)
also reject changes to the reference, error, transaction or verified store shape.

Passing this screen qualifies a profile for broader review. Before changing
defaults, repeat on independent complex programs, compare each option
alone, examine stack and compute limits, reproduce the linked checks
and obtain independent review and an explicit owner decision. The CI
never enables a default. The 17-path evidence excludes the additional
transfer, Anchor and Token-2022 suites.
