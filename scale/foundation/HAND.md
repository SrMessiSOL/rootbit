# Hand calling the original Lever

The [Foundation examples](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/cross-program-invocation)
split a toggle into two programs. Hand receives a name and requests a switch.
Lever owns the power account and changes the byte. In each paired test,
the same signed transaction runs once with the Rootbit caller and once
with the original caller. Both banks load the **same original Lever ELF**
at the same address. This isolates the caller and keeps the callee's
validation, logs and compute in the measured transaction.

## Promises for the tested subset

- **OnlyIf**. The switch account is writable, contains a single boolean
  byte, and belongs to the installed Lever. The Rootbit caller pins its
  target at compile time. The original accepts a supplied target. This
  comparison always supplies the pinned target except when testing its
  absence. Neither caller requires the fee payer to authorize the toggle.
- **Works**. A valid single-byte UTF-8 name and sufficient compute allow
  one toggle per successful call. The [Native caller](hand_native.root)
  forwards the four-byte little-endian length followed by the name. The
  [Pinocchio caller](hand_pinocchio.root) takes the raw byte and prefixes
  the switch selector 1.
- **Effect**. Every CPI targets Lever at depth two and presents only the
  power account. The [runner](hand.py) checks exact data and position,
  every account after execution, the fee, first error, instruction index
  and signed transaction hash. Late failure must undo the preceding
  successful switch. Only the fee persists.

## Evidence

Both variants switch on and off, switch twice in a single transaction,
and exercise ASCII boundaries with three consecutive calls. Invalid
names fail at different stages. In a two-call transaction with names
`41` and `ff` in hexadecimal, the expected observations are

| Caller | Inner data in execution order | First error | Power byte |
| --- | --- | --- | --- |
| Native | `0100000041` | BorshIoError at instruction 1 | restored |
| Pinocchio | `0141`, `01ff` | InvalidInstructionData at instruction 1 | restored |

Native rejects malformed UTF-8 before forwarding. Pinocchio forwards
the byte and the original Lever writes the switch byte before it rejects
the name. Native also covers an omitted Lever on the first or second
call. The 14 cases comprise eight successful and six rejected transactions
with 19 recorded inner instructions per side.

The report gives the caller's size separately from the dependency path,
SHA-256 and size. It excludes general log equality, arbitrary target
selection, other lengths, initialization, malformed switch state, other
account layouts and compute exhaustion. A one-byte implementation has
less coverage than either original. Its size cannot establish a general
compiler advantage.

Run with the upstream `basics` directory inside `elf`. Each variant
requires both `programs/hand.so` and `programs/lever.so`.

```sh
python -B -c "from scale.foundation.hand import run; print(run('elf'))"
python -B -m unittest discover -s tests -p test_foundation_hand.py
```

The optional sweep checks every one-byte value in each original ABI.
Each variant has 128 valid names and 128 rejected names. The initial
bit alternates with the input byte. This covers one state per value.
All 512 comparisons overlap the same scope
as the selected transactions and stay outside the paired totals.

```sh
python -B -c "from scale.foundation.hand import sweep; print(sweep('elf'))"
```

Without a Lever ELF the smoke tests use the local Rootbit toggle model
and label its origin `rootbit-model`. Such rows always remain model-only,
even if the Hand ELF is present. The tests also change a forwarded name
without changing the toggle to confirm that CPI byte drift fails the run.
