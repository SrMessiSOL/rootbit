# Signed log comparisons

The [runner](logs.py) isolates logging from the account-state matrix.
It compares [Foundation examples](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics)
under Native, Pinocchio and Anchor. All inputs have a signed fee payer
and only Anchor Carnival passes it as a writable signer. Each pair uses identical signed transaction
bytes, program ID, data and fee. Each side must reproduce the full receipt
in two fresh LiteSVM banks. Results count each pair once.

## Which claims are tested?

- **OnlyIf**. The inventory must match the pinned upstream revision,
  path, framework, topic, program ID, ELF length and SHA-256 digest.
  The Anchor discriminators use the first eight bytes of SHA-256 of
  `global:hello`, `global:go_to_park` and `global:play_game`.
- **Works**. Each valid instruction succeeds. Park covers the names
  `Rootbit!`, ` Ada~42!` (leading space) and `T9-A_B7?`, each at heights
  0, 5, 6 and 4,294,967,295. Only heights above 5 get congratulations.
- **Effect**. The payer loses only the fee and the executable is unchanged.
  The complete trace must match its own expected runtime framing, invocation,
  ordered messages, compute line and success. Any unexpected log fails.
  Anchor's instruction banner is required on both sides.

| Example | Native | Pinocchio | Anchor |
| --- | --- | --- | --- |
| Hello | Empty data | Empty data | Eight-byte discriminator |
| Park | u32 length 8, name, u32 height | Eight bytes, u32 height | Discriminator, u32 length 8, name, u32 height |

Integers are little-endian. All 36 Park comparisons require literal
equality of the application messages. The five Hello comparisons require
the exact greeting and the same ID in two different representations.
Rootbit logs the bare base58 ID. Native and Anchor add a label, while
Pinocchio prints the 32 decimal bytes. Each representation is checked
against the actual program address. The two non-Anchor programs run
under two different addresses each. The results include 39 distinct
signed transactions across Hello and Park because Native and Pinocchio
share the Hello inputs.

## Repository layout, Carnival

Native and Pinocchio use the same length-prefixed wire format for
`Ring Toss`. The Rootbit subset requires an eight-byte visitor name,
the four-byte category `game` and this nine-byte attraction. Two u32
fields encode height and tickets. Check all three string lengths and
the category and attraction bytes. The three Park names each visit
with zero, two, three and 4,294,967,295 tickets. At least three tickets
earn five attempts and a teddy bear. Fewer tickets must still succeed
with the exact apology, including spaces. Height has no effect.

The 24 comparisons add 12 distinct signed inputs. Compare all messages
including the welcome and title without normalization. Another 12 pairs
cover Anchor PlayGame. Its wire data contains the eight-byte discriminator,
name, tickets and game string. Its writable signer pays only the fee, and
its instruction banner replaces the welcome line. The tests check the
same name and ticket combinations. Other attractions are excluded. The
earlier adapted menu experiment uses different instruction bytes and
is kept separate from these signed comparisons.

These are scoped successful cases. Variable-length and non-ASCII names,
general Anchor instruction handling, other accounts and compute exhaustion
are outside the claim. Malformed input tests check Rootbit alone.
ELF sizes and CU include different formatting and input handling costs.

## Reproduction

Run the [tests](../../tests/test_foundation_logs.py) locally with
`python -B -m unittest discover -s tests -p test_foundation_logs.py`.
After the [Foundation build](README.md), use the same group, ELF directory
and inventory as that build. Choose `core` or `anchor` and give each group
a separate output directory.

```sh
python -B -m scale.foundation.logs --group core --inventory ../report/foundation.json --elf-dir ../elf --out ../report
```

The runner writes `foundation-logs.json` with both receipts for each case,
and `foundation-logs.md` with separate exact and normalized counts.

## Attribution

[greeting.root](greeting.root) and [park.root](park.root) come from the local
Rootbit experiments at `748bfb056773c6fa2ea279cd126f0c1ef87116bc`.
Both sources are included here so replay requires no other Rootbit branch.
Copyright (c) 2026 Rootbit contributors, [MIT](../../LICENSE).
[greeting_anchor.root](greeting_anchor.root), [park_native.root](park_native.root)
and [park_anchor.root](park_anchor.root) adapt those fixtures to the
respective wire layouts and instruction banners.
