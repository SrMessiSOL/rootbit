# Bounded Borsh in Rootbit and the TypeScript SDK

The two Rootbit handlers validate variable-length fields in the compiled
program. [The standalone TypeScript codec](../../sdk/borsh.ts) encodes the
same Borsh bodies without runtime dependencies. The first example keeps the field order of
[Solana Foundation Favorites](https://github.com/solana-foundation/program-examples/blob/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/favorites/anchor/programs/favorites/src/lib.rs).
The second uses a different program, [Lever](https://github.com/solana-foundation/program-examples/blob/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/cross-program-invocation/anchor/programs/lever/src/lib.rs).

## Send the original bytes

```ts
import { decode, encode, struct, u64, utf8, vector } from '../../sdk/borsh.ts'

const favorites = struct({ number: u64, color: utf8(50), hobbies: vector(utf8(50), 5) })
const fields = { number: 17n, color: 'azul', hobbies: ['棋', 'música'] }
const body = encode(favorites, fields, 336)
const decoded = decode(favorites, body, 336)

const lever = struct({ name: utf8(64) })
const visitor = encode(lever, { name: 'Renée 🦊' }, 68)
```

Prepend the original eight instruction bytes from the trusted Anchor IDL.
For these examples the bytes match the first eight digest bytes of
SHA-256 on `global:set_favorites` or `global:switch_power`. Preserve the
caller’s existing program ID and account order. The SDK example encodes the
body only. Signing, account selection and RPC stay with the client.

* **OnlyIf**. The client accepts the declared fields in schema order.
  Each string has a byte budget, each vector has an item budget, and the
  full body must fit the supplied limit. Borsh prefixes are little-endian
  u32 values. The supported integers are u8, u32 and u64, with bigint for u64.
* **Works**. Empty strings, empty vectors, embedded NULs, leading U+FEFF
  and non-ASCII characters round-trip. No Unicode normalization occurs.
  The codec rejects unpaired JavaScript surrogates, invalid UTF-8, truncated
  bodies, extra bytes and counts that cannot fit in the remaining input.
* **Effect**. Encoding returns fresh bytes. Decoding an instruction consumes
  every byte. For a Favorites account, check its address, owner, 344-byte
  allocation and account discriminator first. Use
  `decodePrefix(favorites, account.data.subarray(8), 336)` and inspect
  `bytesRead`. After a shorter update the unused tail can still contain
  bytes from the previous value.

## Validate the suffix in the program

The [Favorites handler](borsh_favorites.root) reads a fixed discriminator
and number followed by a bounded string and a vector of bounded strings.
The byte budget for the variable suffix is `4 + 50 + 4 + 5 × (4 + 50) = 328`.
The two u64 fields in the account add 16 bytes for a total of 344.

```root
input selector:u8 rest:u8[7] number:u64
borsh color:string[50] hobbies:vec_string[5,50]
```

The suffix must decode exactly before account validation. Invalid UTF-8,
truncated fields or out-of-range counts return 102. After creating the
canonical PDA for the writable signer, `store_borsh prefs.payload` copies
the validated bytes, including the length prefixes, into the final
`payload:u8[328]` field. The remaining allocation stays zero.

The [Lever handler](borsh_lever.root) uses `borsh visitor:string[64]` after
the eight-byte discriminator. With a valid visitor and a writable, correctly
typed program account it flips the stored boolean and preserves seven
padding bytes. The visitor is validated and discarded. Anchor also logs
the visitor's name. Log contents are outside this comparison.

These programs are distinct from the [fixed-layout ports](README.md).
Build each with the shared experimental profile in GitHub Actions.

```sh
python -B rootbit.py bundle --profile experimental 211=interop/anchor_port/borsh_favorites.root -o favorites-borsh
python -B rootbit.py bundle --profile experimental 226=interop/anchor_port/borsh_lever.root -o lever-borsh
```

Each build emits a standalone TypeScript client alongside the ELF and IDL.
Use `encode` and `decodeInstruction` for the **whole instruction**. Read the
first eight u8 field names and offsets from the IDL to supply the selector
and remaining discriminator bytes. Favorites adds `number` as bigint,
`color` as a string and `hobbies` as a string array. Lever calls the string
`visitor`. These names differ from the Anchor reference's `name` argument
but produce the same bytes. See [the bridge](borsh.mjs) for both clients.

## Where the original programs behave differently

Favorites allocates room for the discriminator, the u64 and the longest
declared fields. Its `max_len` attributes size the allocation. A color or a
hobby over 50 bytes, or six short hobbies, can still fit when other fields
are shorter. Lever has no 64-byte visitor rule on chain. The four policy
cases deliberately send independently encoded bytes to both programs after
the SDK refuses them. Anchor accepts these values. Rootbit enforces the
declared bounds with error 102 before any CPI.

For a well-formed second write, Anchor's `init_if_needed` updates the
existing Favorites account and preserves any unused tail. Rootbit's
`fresh` declaration rejects that account with error 6, rolling back the
first write in the same transaction. Both programs retain the initial
creation CPI in the trace. If the second write is malformed, both must
reject at instruction index 1 with error 102 and roll back creation.

## Reproduce in GitHub Actions

The [Anchor matrix job](../../.github/workflows/program-matrix.yml) uses
Node 24, Python 3.13 and [pinned LiteSVM dependencies](../../tools/security/litesvm.lock).
After building Solana Foundation `program-examples` at
`dbda10716155e8a00ca2023d8660c32035bf17c4`, run from the `rootbit` checkout.

```sh
python -B -m interop.anchor_port.borsh --elf-dir ../elf --inventory ../report/foundation.json --out ../report
```

[SDK checks](../../sdk/borsh.test.mjs) include golden bytes, byte subviews,
all truncations of a sample payload and impossible u32 lengths.
[The TypeScript bridge](borsh.mjs) checks the SDK and both generated
clients against an independent [Python model](borsh.py). Each client must
encode exactly the modeled bytes and decode the original values. The
generated readers must reject malformed inputs and extra trailing bytes.
The client checks use the TypeScript source hashed in each build manifest.
Accepted inputs use SDK bytes.
For rejections the model supplies the original bytes. The harness checks
the inventory commit, paths, IDs, lengths and ELF hashes before signing.
It signs once per pair and runs each ELF twice in fresh LiteSVM banks, comparing the
first error and position, account bytes and balances, fees, inner System
instructions, rollback and reproducibility of compute usage.

| Original 21 transactions | Both programs accept | Both reject malformed input | SDK and Rootbit enforce stricter bounds | Rootbit requires a fresh PDA |
| --- | ---: | ---: | ---: | ---: |
| Favorites | 4 | 4 | 3 | 1 |
| Lever | 5 | 3 | 1 | 0 |

Each program also receives 12 separate UTF-8 controls. These include a
valid string at Unicode encoding boundaries, ten malformed sequences and
a late failure after an initial success. Favorites places the malformed
bytes inside the second hobby to check validation past the first item.
The early Actions check runs the Rootbit ELFs against the independent
model and deliberately corrupts the last expected PDA byte. This must
trigger an account mismatch.

```sh
python -B -c 'from interop.anchor_port.borsh import check_local_models; check_local_models()'
```

Inspect `foundation-borsh.md` for the comparison and `foundation-borsh.json`
for the build manifest, signed transaction hashes, complete instruction
bytes, SDK source hash, ELF hashes and outcomes. The original `cases` and
extra `utf8_controls` are reported separately. Each case retains the SDK
and Anchor observations alongside the Rootbit outcome. The checks
exclude arbitrary Borsh schemas, deployment and transport. ELF sizes and
compute use reflect different program scopes and logging behavior.
