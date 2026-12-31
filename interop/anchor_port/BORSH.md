# Bounded Borsh in the Rootbit TypeScript SDK

Use [the codec from this checkout](../../sdk/borsh.ts) to prepare variable
instruction bodies for Anchor clients. The module is standalone and has no
runtime dependencies. The first example keeps the field order of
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

## Client policy and on-chain behavior

Favorites allocates room for the discriminator, the u64 and the longest
declared fields. Its `max_len` attributes size the allocation. A color or a
hobby over 50 bytes, or six short hobbies, can still fit when other fields
are shorter. Lever has no 64-byte visitor rule on chain. The four policy
cases deliberately send independently encoded bytes to the original programs
after the client refuses them. Client-side limits cannot enforce a program
invariant.

The [fixed Rootbit handlers](README.md) still have a smaller input domain.
The counted dispatcher in this revision supports a single trailing array
with a u8 count and fixed element stride on plain entries. Borsh needs
u32 byte lengths, nested variable-width strings and, in Favorites, a PDA.
The SDK keeps the original format. Native dynamic decoding and validation
in Rootbit remain open. This experiment measures SDK compatibility with
Anchor. It gives no Rootbit ELF performance result.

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
[The TypeScript bridge](borsh.mjs) compares both encoding and decoding to
an independent [Python model](borsh.py). Accepted inputs use SDK bytes.
For rejections the model supplies the original bytes. The harness checks
the inventory commit, paths, IDs, lengths and ELF hashes before signing.
It runs each transaction twice in fresh LiteSVM banks, comparing the
first error and position, account bytes and balances, fees, inner System
instructions, rollback and reproducibility of compute usage.

| Expected transactions | SDK and Anchor accept | Both reject malformed input | SDK alone rejects by policy |
| --- | ---: | ---: | ---: |
| Favorites | 5 | 4 | 3 |
| Lever | 5 | 3 | 1 |

Inspect `foundation-borsh.json` for each signed transaction hash, complete
instruction bytes, original ELF hash, SDK source hash and outcome. These
cases include create, update, double toggle, and late failures after a
successful first instruction. Counts refer to transactions in this suite.
Keep them separate from the fixed-handler comparison. The checks exclude
logs, arbitrary Borsh schemas and transport or deployment behavior.
