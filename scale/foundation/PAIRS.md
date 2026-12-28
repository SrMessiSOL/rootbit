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
| [Classic token transfers and Token-2022 guard](TOKENS.md) | 3 | 11 | 10 | 1 |
| [System account creation](SYSTEM.md) | 2 | 16 | 6 | 8 |

These are scoped behaviors, with 74 observed inner instructions per side
across the matching cases. Identical transactions can appear with different
initial states or implementations. Logs and full instruction coverage
remain outside the comparison. Fourteen cases differ in first error with
unchanged application accounts. One changes the outcome and final state
because the Pinocchio transfer can create an absent token account.
The runner replays these 15 differences whenever all references are
present and requires their exact outcomes until reviewed. They contribute
no matches or CU to the main table.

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
build. `--sweep` also tests the full three-signature CreateAccount length
range separately from the matching cases. See [build steps](README.md).
The outputs are `foundation-pairs.md` and `foundation-pairs.json`.
