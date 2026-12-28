# Timelock cancellation on Pinocchio and Anchor

## Promises

- **OnlyIf**. Require the signer stored as admin, the expected account
  owners, valid layout headers, a proposal pointing to the supplied vault,
  and distinct writable admin and proposal roles. Rootbit additionally
  checks the canonical proposal address against the supplied index.
- **Works**. For a correctly initialized proposal, adequate compute and
  space for the refund, the admin can cancel either action. Cancellation
  is independent of the withdrawal amount and does not wait for execution.
- **Effect**. Refund every proposal lamport to the admin, retire the
  proposal and leave the vault untouched. There are no CPIs. A failed
  later instruction restores earlier refunds and proposal accounts.
  The fee payer pays exactly the signature fees even on failure.

Rootbit supplies an extra little-endian u64 proposal index. The original
cancellation operations do not take this argument. Each trial therefore
uses two different signed transactions and identical starting accounts.
Results measure adapted workflows only. The index is a caller assertion
checked against the PDA, not a proof of its initialization history.

## What was measured

The [Pinocchio fixture](cancel_pinocchio.root) adapts the local signed
Solana examples experiment at `dc3bf6d`. The [Anchor fixture](cancel_anchor.root)
uses the original Anchor account and instruction discriminators. The
[runner](cancel.py) independently constructs the layouts and inputs from
the [pinned timelock examples](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/security/timelock).
It derives the program-specific vault and proposal PDAs and tests
withdrawal, delay change, the last index before u64 counter exhaustion
and two refunds in one transaction. Missing signatures, foreign owners,
malformed records, other administrators and incorrect vault links must
fail. Both a bad link and a missing account after the first cancellation
must restore every proposal and the prior admin balance.

| Original | Adapted successes | Adapted rejections | First errors that differ | Compact scan CU saved |
| --- | ---: | ---: | ---: | ---: |
| Pinocchio | 4 | 11 | 3 | 106 |
| Anchor | 4 | 10 | 0 | 100 |

On Pinocchio a different administrator yields `IncorrectAuthority` in
the original and `Custom(17)` in Rootbit. A foreign vault or proposal
yields `InvalidAccountOwner` in the original and `IllegalOwner` in
Rootbit. Each outcome is checked independently. The two extra Rootbit
controls supply an incorrect index and must return `InvalidSeeds`.
They are excluded from adapted counts.

The [shared replay](extra.py) checks every modeled account, fee, error,
instruction index, and absence of inner calls. Each image runs twice
in fresh LiteSVM banks. The ordinary scan and the optional compact scan
must reproduce the same signed message and effects. The latter reduced
the two Rootbit images by 16 bytes each and reduced CU in all 29 cases.
This smaller saving coexists with a large variable cost of checking the
canonical PDA. On the Anchor layout, the high index (bump 255) took
1,711 CU and withdrawal at index 5 (bump 251) took 7,711 CU in the local
ordinary builds. The original cancel handlers omit that derivation.
The reports include canonical bump values for present proposal accounts.
Early failures can exit before a derivation.

The tests exclude vault initialization, proposal creation, execution,
arbitrary or aliased account layouts, exhausted compute and complete
history properties. They establish neither instruction equivalence nor
an overall performance ranking.

## Reproduction

After the [pinned build](README.md), use separate result directories.
The command writes `foundation-cancel.json` and `foundation-cancel.md`.

```sh
python -B -m scale.foundation.cancel --group core --inventory core/foundation.json --elf-dir elf --out core
python -B -m scale.foundation.cancel --group anchor --inventory anchor/foundation.json --elf-dir elf --out anchor
python -B -m unittest discover -s tests -p test_foundation_cancel.py
```

The unit tests exercise the Rootbit model alone. The two upstream replay
commands also require the program ID, framework, topic, path, byte count
and SHA-256 in the pinned inventory to agree with the supplied ELF.
