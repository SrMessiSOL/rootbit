# Rootbit token escrow

[Open the experimental PR](https://github.com/SrMessiSOL/rootbit/pull/133)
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

### What the maker signs

The [four handlers](../../examples/custody/escrow/) bind the original
beneficiary, amount, custody account and expiry to the deposit. For the
sample escrow, the maker has two ways to settle it.

| Slot | Action | Effect |
| --- | --- | --- |
| 200 | Open | Move 1,000,000 raw units from the maker to custody. |
| 216 | Pay | Move the full deposit to the fixed recipient. |
| 217 or later | Refund an unpaid deposit | Return the full deposit to the maker. |
| After either settlement | Close | Recover rent on the escrow and custody accounts and any surplus. |

Expiry never moves funds on its own. A payment reviewed before slot 217
can expire before the maker signs. Cancel the old review, select **Find
escrow** and check that the refund goes to the maker before simulating
again. Payment and refund are mutually exclusive.

## Build the same client from the Developer Preview

Use the [installed Preview](../../PREVIEW.md) and check that
`rootbit doctor` reports the commit of your checkout. From the repository
root, choose a new output directory and run this command.

```sh
rootbit bundle --profile experimental -o escrow-client 0=examples/custody/escrow/0_open.root 1=examples/custody/escrow/1_pay.root 2=examples/custody/escrow/2_refund.root 3=examples/custody/escrow/3_close.root
```

The resulting directory contains `program.so`, `manifest.json` and four
IDL and TypeScript pairs. In [escrow.ts](escrow.ts), follow `build` from
the selected action to the corresponding numbered TypeScript client.
The [Kit adapter](../../sdk/kit/adapter.ts) assembles two instructions
in one transaction. The first ensures the destination token account
exists. The second calls the selected handler. The
[wallet bridge](wallet.ts) requests the maker's signature only after
review, simulation and a fresh slot check.

Compare `elf_sha256` and the four `typescript_sha256` digests in the
manifest with the wallet evidence for the same commit. The offline HTML
is self-contained and does not load later changes to your local files.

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

[CI](ci.sh) builds the app from the experimental CLI bundle. With
`ROOTBIT_PREVIEW_CLI` set to the installed executable, the job builds
outside the checkout, compares every output file with a source build
and uses the installed clients for the browser. It checks the standalone
HTML offline and exercises both outcomes in Chrome. A second build uses
a disposable program ID with intercepted RPC and two test wallets.

- The [browser test](browser.mjs) checks refusal, a failed simulation,
  a changed account and a changed message. It advances the slot after
  simulating a payment and checks that the expired review never reaches
  the wallet for signing.
- [LiteSVM](../../tools/custody/browser_replay.py) executes six original
  browser transactions across two fresh banks. Both deposits open at slot
  200 and both escrows close at 217. One pays at 216. The other refunds at
  217. The replay checks signatures, instruction bytes, privileges, fees,
  inner calls, token balances and rent.
- The replay also simulates each signed settlement on the wrong side of
  expiry. It expects error 7003 at instruction index 1 and unchanged
  accounts. These two simulations do not submit transactions.

The wallet and simulated RPC fixtures exist only in CI. The separate
`wallet-evidence-<commit>` artifact contains screenshots, the build manifest
and replay results. This example is experimental and unaudited.
