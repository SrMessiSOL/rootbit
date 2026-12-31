# Port two Anchor instructions without changing the client message

These exercises add initial PDA creation to two paths in the
[Foundation transition suite](../../scale/foundation/transition.md). They use
the original program IDs, account order and Anchor discriminators. Both
examples come from Solana Foundation's `program-examples` at
`dbda10716155e8a00ca2023d8660c32035bf17c4`. These are two subsets of programs
already present in that inventory. Count the programs once.

| Upstream source | Rootbit scope | What to keep on the wire |
| --- | --- | --- |
| [PageVisits](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/program-derived-addresses/anchor/programs/anchor-program-example/src) | [Create](visits.root) a fresh canonical PDA and [increment](../../scale/foundation/transition_visits.root) it in the same transaction | Writable signer, writable page, System for creation. Increment takes the user and page. The 13 account bytes are the 8-byte discriminator, LE u32 count and u8 bump. |
| [Favorites](https://github.com/solana-foundation/program-examples/blob/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/favorites/anchor/programs/favorites/src/lib.rs) | [Create](favorites.root) a fresh canonical PDA with a number, a three-byte ASCII color and one three-byte ASCII hobby | Writable signer, writable favorites, System. After the discriminator, encode LE u64, length 3, color, count 1, length 3, hobby. Lengths and count are LE u32. The account has 34 populated bytes and 310 zero bytes. |

For UTF-8 strings and variable vectors in both the SDK and the generated
program, see [bounded Borsh in Favorites and Lever](BORSH.md). The Rootbit
handlers below retain a fixed layout for comparison.

## Build via the CLI

Run these commands from the repository root in GitHub Actions, with new output directories.

```sh
python -B rootbit.py bundle --profile experimental 36=scale/foundation/transition_visits.root 166=interop/anchor_port/visits.root -o visits-out
python -B rootbit.py bundle --profile experimental 211=interop/anchor_port/favorites.root -o favorites-out
python -B rootbit.py bundle --profile experimental 36=scale/foundation/transition_visits.root 166=interop/anchor_port/visits.root --error-map interop/anchor_port/visits.errors.json -o visits-anchor
python -B rootbit.py bundle --profile experimental 211=interop/anchor_port/favorites.root --error-map interop/anchor_port/favorites.errors.json -o favorites-anchor
```

1. Translate account roles, PDA seeds and ownership first. A `fresh` declaration,
   `pda` and `create_pda` give a single place to review allocation, rent and
   signing. For PageVisits the seeds are `"page_visits"` and the payer's public
   key. Store the canonical bump for later increments.
2. Preserve the complete Anchor instruction prefix. The dispatcher selects by
   byte zero. Each handler also checks `wire64(0)` against all eight bytes.
   For these programs those bytes come from SHA-256 of `global:<handler>`.
   The account prefix uses `account:<type>` instead. When using generated
   bindings, supply the remaining seven instruction bytes and the Borsh fields.
3. Choose the error contract. For clients that handle Anchor codes, pass
   `--error-map` as shown above. The same checked compiler and dispatch
   options build both variants. The error map changes the ELF and is
   recorded in the build manifest. The [replay](replay.py) compares
   both with the same upstream program and signed messages.

| Violation in this set | CLI | Anchor and mapped CLI |
| --- | ---: | ---: |
| Too few accounts | 1 | 3005 |
| Missing signature | 3 | 3010 |
| Wrong PDA | 10 | 2006 |

## Evidence and limits

The Anchor job in [Program Matrix](../../.github/workflows/program-matrix.yml)
builds the pinned Rust programs and supplies the ELF directory and inventory.
The replay checks commit, path, framework, ID, byte length and SHA-256 before
loading either ELF. From the check-out named `rootbit`, the job runs

```sh
python -B -m interop.anchor_port.replay --elf-dir ../elf --inventory ../report/foundation.json --out ../report
```

The suite has 10 PageVisits and 11 Favorites transactions. It signs each
message once per pair and runs both binaries twice in fresh LiteSVM banks.
It checks the failing instruction and error number, fees, complete account
bytes, balances, ownership and System CPI data and keys. Late failures must
roll back creation while retaining its inner instruction trace.
`foundation-migration.md` summarizes default CLI matches and separates numeric
differences. `foundation-migration.json` adds the default and mapped CLI manifests and
`adapted_cases` for the same transactions. The two builds share inputs, so
their case counts cannot be added.

The fixed layout makes PageVisits short. Favorites requires manually spelling
out Borsh lengths, offsets, byte constraints and padding. This port rejects
non-ASCII bytes including valid multibyte UTF-8. It omits variable lengths,
other list sizes and the update branch of `init_if_needed`. The previous
[existing-account exercise](../../scale/foundation/transition_preferences.root)
covers only empty strings and lists. Keep the Anchor implementation for a
client that uses the broader interface. These trials exclude prefunded PDAs,
counter overflow, combinations of simultaneous faults and log equivalence.
Do not infer a drop-in replacement, deployment compatibility, or comparative
language performance from the two smaller ports.
