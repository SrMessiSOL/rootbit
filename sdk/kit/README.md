# Rootbit clients with Solana Kit

Start with the [vault walkthrough](preview/README.md) for a runnable
example from the [Developer Preview ZIP](../../PREVIEW.md#6-build-a-token-vault).
The CLI supplies the selector-specific clients and a typed instruction
index. The example derives the token accounts, checks decoded ownership
and signs transactions only for a disposable bank.

For the same blockhash, key ordering, fee payer and ordered amounts, a client generated
by Rootbit should produce the exact instruction metadata, message and signed
transaction bytes expected by an independent Solana implementation. An invalid
address must fail before signing. A late failing instruction must roll back
the earlier instructions in the same transaction.

This example pins [@solana/kit 8.7.0](https://github.com/anza-xyz/kit/tree/v8.7.0)
and TypeScript 5.9.3. The [SDK](../index.ts) still has no runtime dependency
on Kit. The application supplies Kit's address parser. The resulting
instruction satisfies Kit's `Instruction` type directly.

## Use a generated client

The [adapter](adapter.ts) accepts any Rootbit wire instruction. The example
below assumes that the generated counter client and the SDK entry point
are available as `counter.ts` and `sdk.ts` in the same directory.

```ts
import { type Address, type BlockhashLifetimeConstraint } from '@solana/kit'
import { instruction } from './counter.ts'
import { kitInstruction, compileLegacy } from './adapter.ts'

export function increment(
  programId: Address,
  state: Address,
  payer: Address,
  lifetime: BlockhashLifetimeConstraint,
  amount: bigint,
) {
  const ix = kitInstruction(instruction(programId, { state }, { amount }))
  return compileLegacy(payer, lifetime, [ix])
}
```

The caller supplies the lifetime and chooses how to sign. For a counter,
the writable state account must also sign. Account order and access roles
come from the generated client. Amounts are raw integers, represented by
`bigint` throughout the encoder.

## Open an escrow with a generated bundle client

From the repository root, build the [four escrow handlers](../../examples/custody/escrow)
into a new directory on the GitHub Actions runner.

```sh
escrow=examples/custody/escrow
python -B rootbit.py bundle --profile experimental -o out \
  0="$escrow/0_open.root" 1="$escrow/1_pay.root" \
  2="$escrow/2_refund.root" 3="$escrow/3_close.root"
```

The bundle includes `program.so`, `manifest.json`, an IDL and a TypeScript
client for each selector. Use `0.ts` to open, `1.ts` to pay, `2.ts` to refund
and `3.ts` to close. Place the following example beside `out/`, the
[account helpers](accounts.ts), `adapter.ts` and the SDK entry point named
`sdk.ts` in a Kit project.

```ts
import type { Address, BlockhashLifetimeConstraint } from '@solana/kit'
import { createClassicAtaIdempotent, deriveStatePda } from './accounts.ts'
import { compileLegacy, kitInstruction } from './adapter.ts'
import { instruction } from './out/0.ts'

export async function openEscrow(
  programId: Address, feePayer: Address, lifetime: BlockhashLifetimeConstraint,
  maker: Address, wallet: Address, mint: Address, payee: Address,
  id: bigint, amount: bigint, until: bigint,
) {
  const [state] = await deriveStatePda(programId, 'escrow', maker, id)
  const { account: custody, instruction: create } =
    await createClassicAtaIdempotent(maker, state, mint)
  const open = kitInstruction(instruction(
    programId, { maker, state, custody, wallet, mint, payee },
    { tag: 0, id, amount, until },
  ))
  return compileLegacy(feePayer, lifetime, [create, open])
}
```

`wallet` is the maker's source token account. `payee` is the beneficiary's
authority. Supply a unique unsigned 64-bit `id`, a positive amount in raw
token units and a future slot for `until`. The maker funds rent and signs
alongside the fee payer. The function returns an unsigned transaction.
Both instructions execute atomically. Later handlers can recover the
custody address with `await deriveClassicAta(state, mint)`. These helpers
use the classic SPL Token program. The [custody replay](../../tools/custody/kit.py)
checks the same helpers against independent PDA, account and instruction
expectations in LiteSVM for escrow, vault and vesting.

## GitHub Actions fixture

The [classic SPL example](spl.ts) uses the same adapter with a generated
RootScript transfer client. The [replay](../../tools/kit/spl.py) submits the
original Kit-signed bytes to LiteSVM. Two message compilers can order keys of
equal privilege differently. The test reconstructs the exact Kit message with
solders, checks signatures, verifies instruction roles, CPI data, state and fees,
and retains both serialized message digests. See the
[MCP fixture](../../tools/agent/README.md) for inputs and scope.

The [round trip](../../tools/kit/roundtrip.py) requests TypeScript over MCP,
compares it with CLI output, and checks the signed bytes against solders.
It replays those bytes in a fresh LiteSVM and compares the result to
[`rootbit_simulate_batch`](../../tools/agent/README.md). This includes a
rejection after an earlier successful instruction in the same transaction.
An [independent Node client](../../tools/kit/decimal.mjs) also drives MCP
with `field_encoding: "decimal"`. Decimal strings carry every account
field and input through JSON, even above JavaScript's safe integer limit.
CI checks the same transaction digests and committed balances with both
MCP encodings.

On the disposable Node 24 runner, copy this directory into the temporary
workspace and add `sdk/index.ts` as `sdk.ts` plus the two trusted generated
clients as `counter.ts` and `move.ts`. The programs are
[the counter template](../../rb/templates/counter.root) and
[the two-account transfer](../../examples/v24/move.root). Run in that
temporary directory.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run check
node sign.ts < request.json
```

The [signing fixture](sign.ts) accepts one JSON request per process.
Supply `program` (`counter` or `move`), `programId`, `blockhash`, `accounts`
and `amounts` (an array of unsigned decimal strings). Use `state` for the
counter and `source`, `destination` for the transfer. The fixture requires
the public test actor as state or source. All amounts become instructions
in a single legacy transaction. The output records the message and signed
transaction in base64 and each instruction's data in hex, with ordered keys.

Kit checks all four account roles and parses addresses. The fixture also
checks that mutating the original byte buffer cannot change the instruction,
rejects an invalid address and a duplicate account, and exercises the u64
limit. Both signing keys come from public test seeds. Never fund these
addresses. The fixture uses no RPC, wallet or externally supplied key.
The synthetic block height applies only in this disposable test environment.
