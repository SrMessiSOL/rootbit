# From RootScript to a signed SPL transfer

The Rootbit CLI must build the same ELF as the compiler API. Its generated
TypeScript client must produce the exact program address, ordered accounts,
signer and write flags, and little-endian instruction bytes expected by an
independent Python implementation. The signed message must match as well.
LiteSVM executes the instructions from TypeScript against the CLI-built ELF.
Only disposable test keys are used. No RPC or deployed program is needed.

## Run the demo in GitHub Actions

Run the `rootscript` job in [External compatibility](../../.github/workflows/interop.yml)
on the experiment branch. On its disposable Linux runner, the entire demo
from the repository root is one command.

```sh
bash interop/rootscript/run.sh
```

The runner needs Python 3.12 or 3.13, the hash-pinned packages from
`tools/security/litesvm.lock`, Git, Rust 1.98.1 through rustup, and Node 24.
Node executes the TypeScript modules via native type stripping. The demo
does not install npm packages or run a TypeScript type checker.

Download the `rootscript-<commit>` artifact and open `rootscript.json`.
The top level contains the experimental build. The `pr115/` folder contains
a separate replay against the pinned sibling revision. Each includes a
standalone client example. To inspect the unsigned instructions without a
wallet, run this command in the corresponding artifact directory with Node 24.

```sh
node transfer.mjs < transfer.json
```

The input provides only public keys and amounts as decimal strings. The
client supplies the fixed SPL program address. It checks both Rootbit SDK
adapters with lightweight key constructors, without loading web3.js or Kit.
The runner also rejects a duplicate account, out-of-range amounts, a
non-bigint amount, a truncated payload and altered account privileges.

## What the runner checks

The two upstream examples must produce their checked-in Rootbit source byte for
byte and compile to ELF with the checkout under test. Changing the Memo
instruction name or removing write access from the transfer destination must
produce the corresponding RootScript diagnostic with no generated output.

For Anchor, the runner fetches [Raydium's unmodified CPMM IDL](https://github.com/raydium-io/raydium-idl/blob/e7e0c96fe77bcf6a020b84a44c47a722aac8e359/raydium_cpmm/raydium_cp_swap.json)
and verifies the Git blob ID. A caller passes all 13 named accounts to
`swap_base_input` in reverse order. The generated CPI must restore the IDL
order, read/write/signer modes, eight discriminator bytes and both u64
arguments. Removing the payer's signer flag must produce a diagnostic.
The caller must compile to ELF. No pool, token routing, PDA derivation,
account aliasing or live swap is exercised.

The script fetches [RootScript at 9382af7](https://github.com/glowiedev/RootScript/tree/9382af790561475514d5990e9f9c47eecccf2fb0)
and builds its CLI with the upstream lockfile. The examples use Codama IDLs.
The signed LiteSVM replay executes the generated SPL transfer ELF against
SPL Token starting at balances 7 and 5. Transfers of 3 and 3 then 4 must
succeed. Zero must fail before CPI with status 13. An overdraft of 8 or 6
then 2 must fail at the overdrawing instruction with SPL error 1. The latter
must roll back the first transfer. Check nested instruction data, account
order, both token accounts, authority and payer, including the fee on failure.

`rootscript.json` records revisions, versions, hashes and case results. Memo
and the Raydium caller are compile-only. The three fixtures and three
diagnostics leave editor integrations, deployment, other instructions and
formal equivalence outside the claim.

## Check the same five transfers with Kit and MCP

The standalone demo keeps the generated `.root` sources in its output
directory. The separate [Kit replay](../../tools/kit/spl.py) passes that
exact transfer source to the CLI and the MCP server over stdio with the
`experimental` profile. It compares the build manifest, ELF, ABI and
TypeScript, then type-checks the [Kit signer](../../sdk/kit/spl.ts) against
the MCP-generated client. LiteSVM executes Kit's original signed bytes.

Legacy transaction compilers can order equal-privilege account keys
differently. The replay fixes both signers, checks the writable and
read-only key groups separately, and independently rebuilds each message
with solders in Kit's order. The complete signed bytes must match this
rebuild. The original demo and MCP must agree on the default solders
hashes. In `spl.json`, each case records both key lists and hashes, the
Kit execution and the MCP receipt, including failed transfers and rollback.
