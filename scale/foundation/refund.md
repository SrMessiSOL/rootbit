# Escrow refund on the pinned Foundation examples

The [comparison](refund.py) covers the refund instruction on [three escrow
implementations](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/tokens/escrow).
The [single instruction](refund_once.root) comes from the Solana examples
experiment at `dc3bf6db3c05cfd9289f6a473dc7ef08bedbfc28`. The [Anchor
layout](refund_anchor.root) also checks the eight-byte Offer discriminator.
Inside one Rootbit instruction two signed token calls precede retirement
of the local offer.

* **OnlyIf.** Require the maker signature, the stored maker and mint,
  a valid offer PDA and both associated token addresses. The token program
  must accept both the transfer and the closure. The tests use separate
  roles, an existing destination and a classic SPL mint with six decimals.
* **Works.** With sufficient compute and a valid authority, refund 999
  tokens or close an empty vault. The fee payer is separate from the maker.
* **Effect.** The destination starts with seven tokens and receives exactly
  the vault balance. The mint is unchanged. The vault and offer disappear.
  The maker receives all their lamports, including excess funding. On any
  rejection, every application account returns to its initial state. The
  fee payer still pays the signature fees.

Each framework has two successes and four rejections. The unsigned and
wrong-destination cases reject before any token CPI. With an unrelated
close authority the transfer executes and the second CPI fails. In the
last case an instruction missing its accounts fails after a complete
refund. This checks reversal of both closures in the same transaction.

## What is compared

Rootbit receives an explicit ID and decimals. The original instruction
encodings differ. Native also needs System and Anchor uses a different
role order. These are adapted trials. Each side must match its prescribed
first error, index, account objects, fee and exact inner calls, including
depth, keys and data. Anchor and Rootbit issue TransferChecked. Native
and Pinocchio use Transfer, with a repeated authority in the Native
instruction. All use CloseAccount. The JSON keeps different errors and
CPI traces visible. The reported CU include any logging.

| Rejection | Rootbit | Native | Pinocchio | Anchor |
| --- | --- | --- | --- | --- |
| Unsigned | 3 | MissingRequiredSignature | MissingRequiredSignature | 3010 |
| Wrong destination | 10 | 1 | InvalidAccountData | 2015 |
| Denied vault close | 4 | 4 | 4 | 4 |
| Missing accounts after refund | 1 | NotEnoughAccountKeys | NotEnoughAccountKeys | 3005 |

Numeric entries are custom errors. No behavior is claimed for creation,
taking offers, Token-2022 extensions, aliases, arbitrary mint layouts or
exhausted compute. The upstream ELFs include operations beyond refund.

## Reproduce

After the [Foundation build](README.md), use separate output directories.

~~~sh
python -B -m scale.foundation.refund --group core --inventory core/foundation.json --elf-dir elf --out core
python -B -m scale.foundation.refund --group anchor --inventory anchor/foundation.json --elf-dir elf --out anchor
python -B -m unittest discover -s tests -p test_foundation_refund.py
~~~

The CLI binds each original ELF to the inventory, runs each signed case
twice in fresh LiteSVM banks and writes `foundation-refund.json` and
`foundation-refund.md`. The compact scan replay changes only
`compact_scan` and requires identical signed messages and outcomes.
The two Core references share one Rootbit image and reuse inputs.
Locally the two distinct Rootbit images shrank from 4,712 to 4,696 bytes
and 4,768 to 4,752 bytes respectively. All 18 comparisons saved 12 CU
each against the default scanner. These controls overlap and do not
count as separate additional comparisons.
