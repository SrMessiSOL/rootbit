# Transfers through real token programs

The [replay](token.py) checks three subsets of the pinned Solana Foundation
examples. All accounts use local, synthetic keys. The same signed bytes run
against Rootbit and each original in separate LiteSVM banks.

## Promise and assumptions

- **OnlyIf**. The two classic transfers assume distinct funded, initialized
  token accounts, canonical program IDs and a single signing owner. The
  Token-2022 case uses the same signer model, an initialized mint and a
  test account with the CpiGuard extension. SPL checks the authority and
  balance. The associated token program checks the recipient address,
  mint and owner in the Pinocchio variant.
- **Works**. With the specified roles, adequate compute, sufficient balance
  and no active guard, a valid transfer must debit and credit precisely
  the requested amount. The Token-2022 example transfers one unit at the
  mint's own precision.
- **Effect**. Check complete modeled account objects including the mint
  and fee payer. Check the first failing instruction and SPL error. Also
  check CPI count, order, stack height, program IDs, account indices
  resolved to public keys and payload bytes. A later failure must undo
  previous writes, leaving the transaction fee paid. These observations
  do not establish equivalence for arbitrary inputs or all CPI privileges.

## Cases

| Upstream operation | Successes | Rejections | Recorded CPIs |
| --- | ---: | ---: | ---: |
| Native SPL transfer, selector 3 | 4 | 3 | 9 |
| Pinocchio SPL transfer, selector 2 | 4 | 3 | 18 |
| Pinocchio Token-2022 CPI guard, empty input | 3 | 4 | 9 |

The [native example](token_native.root) sends the quantity through a
single SPL Transfer. The [Pinocchio example](token_pinocchio.root) first
sends CreateIdempotent to the associated token program. Tests include
zero, a partial transfer, two consecutive transfers, a quantity with
the high bit set, insufficient funds, incorrect authority and a late
failure. The [CPI guard example](token_guard.root) uses TransferChecked
and includes a blocked CPI with error 42, insufficient funds with error
1, wrong authority with error 4, mint precisions of 0, 6 and 9, and
late rollback. Each trial compares error and state against a separate
expected result. Logs, aliases, multisig, other extensions and account
creation are outside the measured subsets.

## Compiler decision

Previously the compiler rejected the two successive Pinocchio calls.
[The eligibility check](../../rb/ata.py) recognizes a single pinned,
idempotent associated-account call followed by a terminal classic SPL
Transfer to the same destination. Both token accounts must pass fixed
165-byte layout, ownership and initialization checks before either call.
Under the canonical program contracts the first successful call therefore
cannot create the destination or change its layout. All checks and both
CPIs remain in the emitted image. Generic CPI chains stay unsupported.

This restriction is observable. A separate comparison submits the same
signed transaction with a missing destination. The upstream Pinocchio
program creates the account, spends rent from the payer and transfers one
of ten units. Rootbit returns error 6 before CPI and leaves all ten units
in the source. The comparison checks six upstream CPI records, no Rootbit
CPI, both fee debits and the complete affected accounts. Drift on either
side requires review. This case stays outside the 21 matches. A manual
check also saw different errors on truncated, uninitialized and wrongly
owned destinations, which remain outside the comparison. The
[regression tests](../../tests/test_foundation_token_ata.py) also check
a short account, an incorrect owner, an uninitialized token account, a
noncanonical destination, alternative targets and malformed CPI sequences.

## Replay

With the [Foundation build](README.md) under ../elf, run from the
compiler checkout with the pinned LiteSVM dependencies.

~~~sh
python -B -c "from pathlib import Path; from scale.foundation.token import run; print(run(Path('../elf')))"
python -B -c "from pathlib import Path; from scale.foundation.token import differences; print(differences(Path('../elf')))"
python -B -m unittest discover -s tests -p 'test_foundation_token*.py'
~~~

Passing no ELF directory runs Rootbit and the model only. Passing a
directory requires all three binaries. Logging, initialization, dispatch
and guard coverage differ across these programs, so the per-case sizes
and CU support diagnostics within these measured subsets.
