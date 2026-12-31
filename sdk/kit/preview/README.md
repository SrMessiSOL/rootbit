# A vault client with Solana Kit

The maker deposits 100 raw units of one classic SPL token. Only the maker
can withdraw to a token account they control. A withdrawal of 25 leaves
75. Closing after the last withdrawal returns both rent deposits to the
maker. A separate signer pays transaction fees, even on failure.

## Build the instructions

From the generated vault project, run `rootbit bundle`. This writes the
linked Solana program and a client for each selector into `build/`. Use
Node 24 in the project's `client/` directory.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run check
node demo.ts
```

The demo prints the derived addresses, instruction bytes and message
sizes. It uses public test keys and a disposable blockhash. It never
contacts an RPC endpoint. Do not fund these addresses.

## Follow the client

[vault.ts](vault.ts) imports three generated clients. The function below
prepares a transaction with a caller-supplied fee payer and blockhash.
The maker must already have a funded associated token account for the
mint. The two opening instructions create the custody token account if
needed and fund the vault atomically.

```ts
import type { Address, BlockhashLifetimeConstraint } from '@solana/kit'
import { compileLegacy } from './adapter.ts'
import { vaultClient } from './vault.ts'

async function prepareDeposit(
  program: Address, maker: Address, mint: Address,
  payer: Address, lifetime: BlockhashLifetimeConstraint,
) {
  const vault = await vaultClient(program, maker, mint, 7n)
  return compileLegacy(payer, lifetime, await vault.open(100n))
}
```

Use a distinct ID per live vault. The client derives the maker's token
account, state PDA and custody address. It uses `bigint` for IDs and raw
amounts. `vault.withdraw(25n)` and `vault.close()` each return a single
Kit instruction. The program enforces the balance at execution time.
`vault.remaining(account)` checks the state address, program owner,
layout and custody address before returning the recorded obligation.
It does not check the live SPL balance or authenticate the source of the
account data.

## Check the signed transactions

The Developer Preview replay uses the project's actual `build/program.so`
and the same client in [demo.ts](demo.ts). The fixture signs with disposable
keys in Node. An independent Python model checks the serialized instructions,
signatures, fees, inner calls, rent and exact account contents in LiteSVM.

| Transaction | Expected result | Remaining |
| --- | --- | ---: |
| Deposit more than the source holds | SPL error 1 at instruction 1, both creations roll back | No vault |
| Deposit 100 | Success | 100 |
| Withdraw 25 | Success | 75 |
| Withdraw 76 | Error 7004 | 75 |
| Remove the maker signature requirement from the instruction | Error 3 | 75 |
| Withdraw 15 and then 61 in one transaction | Error 7004 at instruction 1, first withdrawal rolls back | 75 |
| Withdraw 75 | Success | 0 |
| Close | Success, both rent deposits refunded | No vault |

The signature case deliberately changes account permissions before
signing. The fee payer still signs. Instruction indexes start at zero.
The 61-unit withdrawal would fit before the first transfer. Its failure
after that transfer and the unchanged 75 units demonstrate rollback.
