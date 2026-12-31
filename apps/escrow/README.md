# Rootbit token escrow

[Open the experimental PR](https://github.com/SrMessiSOL/rootbit/pull/131)
and follow the **Rootbit experimental compiler and MCP** run for the commit
you want to inspect. Download `Rootbit-Escrow-<commit>`, extract the ZIP and
open `Rootbit-Escrow.html` in Chrome. The single file includes the generated
Rootbit client, Kit, fonts and graphics.

## Try both outcomes

1. Stay in **Demo** and keep the sample fields. Select **Review deposit**,
   **Simulate** and **Confirm demo**. Amounts use raw units. For six decimals,
   1,000,000 units is one token.
2. Use **Pay recipient** before expiry. Review, simulate and confirm again.
   Then close the escrow. The maker authorizes every operation.
3. Reset the demo from **Demo wallet** and open another deposit. Select
   **Advance demo to expiry** to reach the first slot where only a refund
   is available. Refund the deposit and close the account.

The demo builds unsigned messages and models positions in the tab. Reloading
or switching modes clears them. It uses no RPC, wallet or funds.

## Wallet and deployment boundary

**Devnet** discovers Wallet Standard providers with Solana transaction
signing. Extensions may require a secure web origin to register. The
distributed build has an empty [program ID](config.ts) and cannot submit
transactions. A separately authorized deployment would need the verified
[linked escrow](../../examples/custody/README.md), a trusted program ID set
before bundling, an HTTPS origin and disposable devnet accounts. The client
requires an executable account. This check alone cannot establish code identity.
There is no mainnet mode.

The app uses the Rootbit [SDK](../../sdk/kit/README.md) with the generated
selector clients. It reviews the maker, beneficiary, mint, amount, expiry,
accounts and fee. Simulation is required before signing. A changed account
invalidates the review. The app checks the signed message and signature before
submitting. A slot deadline can still pass while a transaction is in transit.

## GitHub Actions evidence

[CI](ci.sh) builds the app from the experimental CLI bundle, checks the
standalone HTML offline, then exercises both outcomes in Chrome. A second
build uses a disposable program ID with intercepted RPC and a test wallet.
The [browser test](browser.mjs) also checks refusal, a failed simulation,
a changed account and a changed message. [LiteSVM](../../tools/custody/browser_replay.py)
executes the exact signed browser transactions for open, pay and close.
The wallet and simulated RPC exist only in CI. The separate
`wallet-evidence-<commit>` artifact contains screenshots, the build manifest
and replay results. This example is experimental and unaudited.
