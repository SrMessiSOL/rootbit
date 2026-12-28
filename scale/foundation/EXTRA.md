# Signed SOL transfers and Anchor account operations

The [runner](extra.py) compares five callers from the
[pinned Foundation tree](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics).
The inventory binds the source path, framework, topic, program ID, byte
count and SHA-256 to the supplied original ELF. Each pair uses one signed
transaction. Each executable runs twice in fresh LiteSVM banks. Every
run must satisfy the model, including the exact first error and instruction
index, fee, complete account objects, CPI position, depth, target, ordered
keys and data. Repeated CU must agree. Only one run contributes to totals.

## Promises and limits

- **OnlyIf**. SOL transfers require distinct writable roles, a funding
  signature and the prescribed owner for direct debits. System transfers
  pin the executable. Anchor operations check the instruction discriminator
  and the account constraints of the selected operation. The counter and
  lever also check the account discriminator. Inputs use the declared
  account order and exact wire layouts.
- **Works**. For these valid inputs, sufficient funds and compute allow
  a transfer, increment, toggle or account check. A separate wallet pays
  fees. The counter accepts values through the last increment to the u64
  maximum. The lever takes a one-byte UTF-8 name and a 16-byte account.
- **Effect**. A transfer debits and credits the specified amount. A System
  transfer also issues exactly one matching CPI per attempted transfer
  that reaches System. An increment changes only the count. A toggle
  changes only the boolean and preserves all seven padding bytes. Account
  validation leaves the application state unchanged. Any failed transaction
  restores application state, including prior successful calls in the same
  transaction. The fee remains charged.

## Coverage

| Group | Example | Successful | Rejected with same error | Different first error |
| --- | --- | ---: | ---: | ---: |
| core | Native transfer-sol | 6 | 8 | 1 |
| core | Pinocchio transfer-sol | 6 | 8 | 1 |
| anchor | Counter increment | 3 | 11 | 0 |
| anchor | Lever switch | 3 | 14 | 0 |
| anchor | Checking accounts | 2 | 8 | 0 |

The two transfer routes share one executable for each framework. The
dispatcher checks the leading byte once. An unknown operation must still
return the original framework's error. Transfers cover zero, one lamport,
consecutive transfers, a missing account, missing signature and insufficient
funds during a System transfer. Late failures include a second System CPI
with insufficient funds and a direct transfer missing its destination.

The three Anchor fixtures have separate program IDs. The test generates
the eight discriminator bytes independently from the original handler
and account type names. It changes the final byte of the instruction
discriminator on counter and lever, keeping the leading selector valid.
The owner-before-size policy preserves Anchor error 3007 when the owner
and the state length are both wrong. The checking example includes an
already funded candidate because the original role is unchecked.

The JSON includes both the signed transaction hash and independent
before/after hashes for explicitly initialized application accounts.
Identical instructions can run against different account states. Native
and Pinocchio also reuse the same signed transactions. The report counts
distinct signed messages separately. The CU comparison includes the cost
of logging, while log text remains outside the comparison.

## First-error differences

These cases remain separate from matched results and CU totals. Any drift
in either error, even a new agreement, requires review.

| Fault | Rootbit | Original |
| --- | --- | --- |
| Unsigned System transfer, Native and Pinocchio | MissingRequiredSignature | PrivilegeEscalation |

Rootbit checks the funding signature before CPI. Both originals request
the signer privilege from the runtime, which rejects the request before
an inner instruction is recorded.

For the three Anchor handlers the explicit `writable_after_guards` ABI
policy checks the owner, discriminator and pinned targets before the
writable constraints. Five dual-fault cases that used to return 2000 now
match 3007, 3002 or 3008. A valid read-only account still fails with 2000.
The compiler requires a straight-line prefix of checked guards and emits
all writable checks before any update or success. The default ABI is unchanged.

Initialization, arbitrary name lengths, aliased roles, trailing accounts,
overflowing arithmetic, compute exhaustion and exhaustive error precedence
remain outside this evidence. The original binaries can include additional
handlers. Comparing these binary sizes cannot establish language-wide
superiority or equivalent feature coverage.

## Reproduce

Use the [Foundation build and inventory](README.md) for each group. Run
each group in its own output directory because the filenames are shared.

```sh
python -B -m scale.foundation.extra --group core --inventory core/foundation.json --elf-dir elf --out core
python -B -m scale.foundation.extra --group anchor --inventory anchor/foundation.json --elf-dir elf --out anchor
python -B -m unittest discover -s tests -p test_foundation_extra.py
```

The CLI writes `foundation-extra.json` and `foundation-extra.md`.
The unit tests check the Rootbit model, changed CPI bytes, account-state
drift and inventory rejection independently of the original binaries.
