# Page-visit PDA comparisons

The [upstream programs](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/program-derived-addresses)
supply a count and a bump to the create instruction. Both implementations
allocate five zeroed bytes. Neither stores the input count or bump on creation.

## Promises and assumptions

- **OnlyIf**. Rootbit requires a writable signer to fund the new account,
  a fresh writable destination and the System Program. It verifies the
  supplied bump against the user key and the literal seed `page_visits`.
  Upstream uses the supplied seeds for signing. An alternate valid bump is
  permitted, so this is not a uniqueness guarantee.
- **Works**. For the supported layouts, distinct roles, valid seeds,
  positive rent rate, unit threshold, sufficient funds and compute, a fresh destination
  receives rent from the funding signer. The fee payer is separate.
- **Effect**. The account is program-owned with exactly five zero bytes.
  A valid increment updates the little-endian u32 and preserves byte 4.
  An error after creation or increment restores all application accounts
  and only the transaction fee remains charged.

## Evidence

[The harness](pda.py) signs each case deterministically and checks its
transaction hash, error and failing instruction index, every outer account,
fees and the entire observed System CreateAccount CPI trace. This includes
call depth, indices, account order, amount, size and owner. Logs are outside
the comparison. Set up the [core ELFs](README.md) and run from the compiler
checkout with the matrix environment.

```sh
python -B -c "from pathlib import Path; from scale.foundation.pda import run; print(run(Path('../elf')))"
```

Seven Native and eleven Pinocchio cases include different bumps, a second
bank rent rate, missing accounts and a late failure after a successful CPI.
The Pinocchio executable also tests creation followed by two increments,
a rollback after both operations, and a count reaching the u32 maximum.

The Native program routes by input length. Its five-byte Borsh creation
payload begins with a little-endian count. The Rootbit byte dispatcher here
covers only counts with low byte zero and omits the zero-length Native
increment. Pinocchio uses one-byte selectors. The selected Pinocchio
increment cases use exact-size writable program-owned data and avoid
overflow. Extra accounts, duplicate roles, malformed lengths and exhaustive
error-order equivalence remain outside the scope.

## Six first-error differences

Three additional transactions per implementation deliberately exercise
different first errors. These cases are excluded from the 18 matches
and from their relative compute totals.

| Single invalid input | Rootbit | Native and Pinocchio |
| --- | --- | --- |
| Destination address | `InvalidSeeds` | `PrivilegeEscalation` |
| Supplied bump | `InvalidSeeds` | `PrivilegeEscalation` |
| Unsigned funding account | `MissingRequiredSignature` | `PrivilegeEscalation` |

Rootbit checks authorization before attempting the call. Upstream asks
the runtime to authorize the System invocation. Both banks reject
instruction zero, record no completed inner instructions, leave the
destination absent, retain the application accounts and charge only the
transaction fee. The harness requires the exact error on each side.
Changing either error, even to match the other, fails until reviewed.

```sh
python -B -c "from pathlib import Path; from scale.foundation.pda import differences; print(differences(Path('../elf')))"
```

## Decision

A canonical bump search excluded valid supplied addresses and cost more
on seeds requiring retries. Both fixtures now use `explicit_bump`, preserving
the intended admission policy. The pre-CPI address check still costs CU,
and Pinocchio creation is cheaper in the measured cases. The three-argument
`create_pda` reads the bank's rent sysvar without changing the original
account list. A fixed rent constant would fail the second-rate case.
The zero-rate test bank accepted an allocation funded with zero lamports
and then discarded the account. Rootbit rejects this unsupported rate
before invoking System, for explicit and implicit rent and token creation.
It never silently takes an extra lamport from a signer.
