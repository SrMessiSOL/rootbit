# Creating a System account from raw instruction data

The [native](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/create-account/native/program)
and [Pinocchio](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/create-account/pinocchio/program)
examples use the complete length of the instruction as the account size.
The caller supplies neither a rent amount nor an explicit length.
The [Rootbit program](system_create.root) uses `wire_len()` with no selector.
`Compiler.allow_trailing_input` accepts the raw bytes including empty input.
`rent_minimum(span)` reads the active rent sysvar.

The checked entry expression accepts a `u64` byte count and returns
`(span + 128) * rate` as a `u64`. Both arithmetic steps return
`ArithmeticOverflow` on overflow. The input expression executes first.
Sysvar failure, a zero rate and a non-unit multiplier reject the operation. No sysvar
account is added to the instruction. An existing global function or
record with this name retains its meaning. See the independent
[quote tests](../../tests/test_rent_minimum.py) for boundary cases.

## Promises and scope

- **OnlyIf**. Require distinct writable signers for funding and destination,
  with the canonical System Program. A separate synthetic wallet signs and
  pays the transaction fee. Do not create an already funded account.
- **Works**. Given sufficient funds and compute, a fresh destination receives
  exactly the VM rent-exempt minimum for its requested length. The current
  compiler requires a unit exemption multiplier.
- **Effect**. Issue System CreateAccount with the original signers and zero
  owner key. Verify the funding debit, destination balance, owner and exact
  zero-filled bytes against an independent VM model. Preserve all other
  accounts except for the transaction fee. On failure revert the entire
  sequence, including a successful first allocation.

The [runner](system.py) checks signed transaction hashes, instruction error
and index, fees, account objects, and each inner instruction's position,
stack height, program, ordered keys and data. It exercises lengths 0, 1,
127, 128, 512 and 835. In this three-signature legacy layout 835 bytes
produce a 1,232-byte transaction. Different contents at 512 bytes request
the same allocation. Repeating identical signed bytes at rates 6,960 and
1,729 changes the rent deposit from 4,454,400 to 1,106,560 lamports.

Each reference has eight successful and three rejected cases. Insufficient
balance returns System custom error 1. An existing account and a second
allocation of the same address return System custom error 0. The last case
must restore the funding and destination accounts and preserve both CPI
records in the transaction metadata.

## Known differences

For each reference, removing either signature or either write privilege
produces four distinct comparisons outside the matched results. Rootbit
rejects the request before CPI with custom error 3 or 4. The originals
reach the runtime permission check and report `PrivilegeEscalation`.
The rejection index, fee and unchanged account state must still agree,
with no recorded CPI. `differences(elf_dir)` requires both original images.
The runner checks the selected runtime diagnostic, including the exact
key and missing permission. General program logs remain outside the
comparison, along with aliases, additional accounts, other rent
multipliers and behavior under compute exhaustion.

## Where rejection occurs

The runtime can refuse a requested privilege before it records an inner
instruction. An empty CPI trace alone cannot establish where a call stopped.
The original images emit a runtime diagnostic naming the key and its
missing privilege. Rootbit rejects during entry checks. The comparison
requires that the diagnostic be absent for Rootbit. Program log messages
cannot satisfy the runtime diagnostic check.

The [ProgramError encoding](https://docs.rs/solana-program-error/3.0.1/src/solana_program_error/lib.rs.html)
and [InstructionError decoding](https://docs.rs/solana-instruction-error/3.1.0/src/solana_instruction_error/lib.rs.html)
have no status return for `PrivilegeEscalation` or `MissingAccount`.
A custom integer remains a custom error. Reaching the same runtime failure
would require handing the unapproved request to the runtime. Retain the
guards and report the differing errors. A missing role is a separate
case. The raw entry binds `missing_accounts` to `NotEnoughAccountKeys`.
The full role count still needs one branch. Excess roles retain custom
error 1, and a missing role still wins over a missing signature.

The eight additional controls per reference use distinct signed messages.
Each row checks instruction zero, all account objects, fees, empty inner
trace, expected error and the selected runtime line. Four missing-role cases
agree and twelve first errors differ. These controls stay outside the paired counts and
from the eight single-permission differences.

| Faults | Rootbit | Original | Runtime diagnostic |
| --- | --- | --- | --- |
| Omit System, with or without funding signature | NotEnoughAccountKeys | NotEnoughAccountKeys | none |
| Replace System with an unrelated key | Custom(5) | MissingAccount | unknown System program |
| Replace System and omit funding signature | Custom(3) | PrivilegeEscalation | funding signer |
| Make either role both unsigned and read-only | Custom(3) | PrivilegeEscalation | that role's write permission |
| Read-only funding and unsigned destination | Custom(4) | PrivilegeEscalation | funding write permission |
| Unsigned funding and read-only destination | Custom(3) | PrivilegeEscalation | funding signer |

Run from the repository root with the directory containing `basics`.

```sh
python -B -c "from scale.foundation.system import policy_cases; print(policy_cases('elf'))"
```

Run `python -B -m unittest discover -s tests -p test_foundation_system.py`
for model checks. For signed comparisons use the [paired runner](PAIRS.md)
with the two upstream images at `basics/create-account/{native,pinocchio}/program.so`.

## Separate length sweep

To repeat all 836 fitting lengths against each upstream ELF, replace `elf`
with the directory containing `basics` and run from the repository root.

```sh
python -B -c "from scale.foundation.system import sweep; print(sweep('elf'))"
```

This checks one deterministic payload per size, alternating the two rent
rates by parity. It reports how often Rootbit consumed fewer, equal or
more CU, including any differences in logging. These 1,672 comparisons
overlap the standard cases and stay outside the paired totals.
