# Signed Foundation comparisons

The [reference tree](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics)
contains separate Native and Pinocchio implementations. Six original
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
A mismatch with a supplied program always fails. Use fresh output directories.
The outputs are `foundation-pairs.md` and `foundation-pairs.json`.
