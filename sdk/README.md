# Rootbit TypeScript client

Generate [TypeScript](finance.ts) and a [Rootbit IDL](finance.json) from the same program.

```sh
python3 rootbit.py --emit ts compare/full.root -o sdk/finance.ts
python3 rootbit.py --emit idl compare/full.root -o sdk/finance.json
```

Use an ES2020 target. The generated client uses bigint for u64 and has no runtime dependencies. This example encodes a rent transition.

```ts
import { instruction, decodeInstruction, decode_out } from './finance';

export function rent(programId: string, out: string, accountData: Uint8Array) {
  const ix = instruction(programId, {out}, {
    op:11n, a:1000n, b:0n, c:2000n, d:8n, e:1n, f:2n, g:0n, h:0n, i:0n
  });
  return {ix, args:decodeInstruction(ix.data), state:decode_out(accountData)};
}
```

Readers require the exact declared length and support byte subviews. Check account address and ownership before decoding untrusted data. The returned instruction uses string addresses. Signing and transport belong to the caller. The IDL describes Rootbit wire layouts, including field offsets and ordered accounts.

To inspect a local fixture use `python3 rootbit.py debug compare/full.root sdk/rent.json --compact-errors --case 0 --line 6`. Case indices start at zero. The line filter selects trace steps while the state and instruction counts cover the whole invocation. Local counts are distinct from LiteSVM CU.

## Solana adapters in 3.1

The [experimental Solana Kit example](kit/README.md) checks generated
clients against Kit 8.7.0, compiles legacy messages and signs transactions
with disposable fixture keys on GitHub Actions. Use the adapter from this
checkout when reproducing that example.

Install the TypeScript tarball from the [3.4 release](https://github.com/SrMessiSOL/rootbit/releases/tag/v3.4.0) with `npm install ./rootbit-solana-client-3.4.0.tgz`. The package includes the finance example. Generate a client for another program using the CLI above.

```ts
import { toWeb3, toKit, decodeOwned } from 'rootbit-solana-client'
import { PublicKey, TransactionInstruction } from '@solana/web3.js'
import { address } from '@solana/kit'
import { instruction, decode_out, Args } from './finance'

export function prepare(program: string, state: string, args: Args) {
  const wire = instruction(program, {out: state}, args)
  return {
    web3: new TransactionInstruction(toWeb3(wire, PublicKey, bytes => Buffer.from(bytes))),
    kit: toKit(wire, address)
  }
}
```

Use only the adapter and dependencies for your client. Pass trusted expected addresses and the fetched address, owner and data to `decodeOwned(expected, account, decode_out)`. The helper checks equality and applies the generated decoder. It does not authenticate RPC data. The adapters preserve account order and copy bytes. They do not submit transactions.

For local checks run `npm install && npm run build && npm test` in this directory. The offline tests use injected key constructors and address converters.
