# Custody in Rootbit

The [escrow](escrow) holds one deposit of classic SPL tokens. Its maker chooses
a beneficiary authority and an expiry slot at creation. The maker must sign
the entire payment before expiry or the entire refund at or after expiry.
The bank clock determines the boundary. Neither action runs automatically.

| Selector | Escrow | [Vault](vault) | [Vesting](vesting) |
| --- | --- | --- | --- |
| 0 | Open and fund | Open and fund | Open and fund at the current slot |
| 1 | Pay the fixed beneficiary before expiry | Withdraw any positive amount up to the balance | Transfer all newly vested units to the fixed beneficiary |
| 2 | Refund the maker from the expiry slot | Absent | Absent |
| 3 | Sweep surplus to the maker and close | Same | Same |

## Account and instruction contract

Use a separate program ID for each bundle. All amounts are integer token
units. For all selectors, encode `tag:u8 id:u64 amount:u64` followed by
`until:u64` for escrow and vesting. Use little-endian fields and a unique
order ID per maker. The ID derives the state PDA from the program's prefix
(`escrow`, `vault` or `vesting`), maker public key and eight-byte ID. Closing
removes that state. There is no permanent record of previously used IDs.

1. Create the canonical associated token account (ATA) for the PDA and mint
   with the idempotent instruction. Put the open instruction in the same
   transaction. The maker signs, pays rent and supplies a positive deposit.
   Open creates the state PDA and transfers tokens from the maker's wallet.
   A failed transfer rolls back creation. Timed positions require a future slot.
2. To settle an escrow, repeat the deposited amount and expiry. The destination
   token account must belong to the recorded beneficiary for payment or to
   the maker for refund. Its mint must match custody. A separate fee payer
   has no authority to settle. There is no early cancellation or arbitration.
3. For vesting, repeat the original total and expiry. Anyone may trigger a claim
   to the beneficiary. Before expiry, the unlocked amount is
   `floor(total * elapsed / duration)` with a u128 product. Subtract prior
   claims and reject zero. At expiry all remaining units unlock. The vault
   instead requires the maker to sign every withdrawal.
4. Once the remaining obligation reaches zero, the maker may close with
   amount zero, alone or after payment in one transaction. Any extra tokens
   go to the maker's same-mint wallet. Closing returns the ATA and state
   lamports to the maker. Attempts to close early or pay twice fail.

The ATA must have the PDA as its authority, with neither delegate nor
separate close authority. State binds the custody address. A beneficiary is
an authority, so it can receive funds in another token account it owns.
The examples require distinct roles, classic SPL accounts and a fresh
unfunded state PDA. Use a new ID if a state address is occupied. They do
not model Token-2022 extensions, an adversarial freeze authority, replacement
of lost signing keys, or a deployment policy.

## Build and reproduce in Actions

Each directory also contains a `Rootbit.bundle.json` project. From the
vault, escrow or vesting directory, run `rootbit bundle` with the installed
experimental CLI. `rootbit bundle --check` rebuilds in memory and checks
every file in `build/`, including the named TypeScript entry points in
`index.ts`. The project uses a leading u8 selector. Names are unique
ASCII identifiers starting with a letter. Tags are unique integers from 0
to 255. Source files are local to the project. The [Preview guide](../../PREVIEW.md#6-build-a-token-vault)
shows how to use these entry points with Solana Kit. The explicit command
below keeps its original per-selector output for existing integrations.

The [escrow app](../../apps/escrow/README.md) includes a portable offline demo
and a Wallet Standard flow tested in GitHub Actions.
The [Kit guide](../../sdk/kit/README.md) shows a complete open transaction
using the generated TypeScript. The [MCP tool](../../tools/agent/README.md)
accepts the very same sources inline. The tool neither signs nor submits transactions.
For a CLI example in a clean runner, use the following commands from the
repository root.

```sh
d=examples/custody/escrow
set -- 0="$d/0_open.root" 1="$d/1_pay.root" 2="$d/2_refund.root" 3="$d/3_close.root"
python -B rootbit.py bundle --profile experimental "$@" -o "$RUNNER_TEMP/out"
python -B rootbit.py bundle --profile experimental "$@" --against "$RUNNER_TEMP/out/program.so"
```

The [custody job](../../.github/workflows/sdk-proof-mcp.yml) pins the
Python and Node toolchains, dependency hashes and Kit lockfile. Its
[entry point](../../tools/custody/check.py) builds each bundle through the
CLI, stdio MCP in reversed source order, and the benchmark API. It rejects
a one-byte change to the ELF. Download `custody-<commit>` for the images,
manifest, TypeScript and IDLs, proof reports and per-transaction receipts.
Each generated client checks the selector during encoding and decoding.

## What the evidence covers

- [Source policies](../../tools/custody/proofs.py) independently specify
  admission, state updates and CPI requests for the ten handlers. Z3 checks
  the typed model, witnesses at least one successful path per route and
  produces counterexamples for ten changed programs. Each typed IR hash
  must match the corresponding handler in the build manifest. Token balance
  conclusions assume successful fee-free SPL transfers.
- [Linked dispatch](../../tools/custody/dispatch_proof.py) checks instructions
  from each actual ELF. It pins the scan and assumes the resulting pointer
  names a valid length field. It proves safe selector loads, routing and
  error precedence over the full input domains up to handler entry. Each
  width-only build has identical handler bytes to its control. Mutating the
  width guard exposes an invalid load on an empty input.
- [Machine checks](../../tools/custody/machine.py) decode the linked bytes
  from each handler entry. For the distinct serialized account records and
  lengths in `machine.json`, the checker compares admission, CPI descriptors
  and amounts, successful call order and local state changes with a separate
  policy. Permission mutations in the ELF must expose a disallowed first
  CPI request in the model. For linear vesting the caller must establish the
  arithmetic inputs and bounds. The [floor checker](../../tools/custody/machine_ratio.py)
  links decoded register transitions to the existing product and division
  lemmas. A changed multiply must fail this check.
- [Signed replay](../../tools/custody/replay.py) constructs the wire and
  ledger independently, including slot changes, raw token data, expected
  inner instructions, rent and fees. It verifies the failing instruction,
  rollback, conservation and exact state across all builds. The final
  ELF also runs the original transactions signed by [Kit](../../tools/custody/kit.py).
  Order within account privilege groups may differ between message compilers.
  The harness checks the exact signed bytes in Kit order and all effects.

The handler model assumes a stable clock, unit rent multiplier with a
positive rate, successful PDA lookups and successful System and classic
SPL calls. It leaves the maker balance after token closure symbolic.
The runtime, syscall internals, rollback, CU limits and arbitrary account
layouts remain outside the proof. Signed tests exercise concrete runtime
behavior in LiteSVM. There has been no on-chain deployment.

## PDA and CPI comparison against #130

The reference checkout is `542e5aa8ab029565c204ae90226eac12cf3fa593`.
The runner reproduces the reference bytes before comparing four builds.
See `codegen.json` for all receipts and individual changes. The compiler
can point a little-endian u64 seed at immutable instruction data. Account
fields still use copies. The CPI pass shortens signer setup and reuses
eligible descriptor slots after a successful classic SPL transfer when the
next call preserves their role, position and privileges. It retains the
pre-close balance check and never reuses a balance or changes bump search.

| Program | #130 bytes | Seeds only | CPI only | Both | #130 CU | Both CU | Lower / tied / higher CU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Escrow | 13,976 | 13,880 | 13,680 | 13,584 | 242,154 | 241,950 | 28 / 11 / 0 |
| Vault | 10,456 | 10,384 | 10,168 | 10,096 | 189,884 | 189,791 | 17 / 10 / 0 |
| Vesting | 12,624 | 12,552 | 12,336 | 12,264 | 119,093 | 118,987 | 21 / 9 / 0 |

## Historical dispatch comparison through #130

The [reference run](https://github.com/SrMessiSOL/rootbit/actions/runs/52875072854/job/163689749656)
uses the #129 dispatch mapping, then a shared width guard, then exact
account-count reuse. CI also checks control bytes against a separate
checkout of `8e9d1820617833bec9a7260a8fb23917e7ae7504`.
Both optimizations are optional in the low-level
linker. The experimental source profile uses both for eligible bundles.
No option depends on program names, selectors or benchmark IDs.

| Program | Cases | #129 bytes | Width only | Both | #129 CU | Width only CU | Both CU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Escrow | 39 | 14,136 | 14,104 | 13,976 | 242,271 | 242,226 | 242,154 |
| Vault | 27 | 10,576 | 10,552 | 10,456 | 189,959 | 189,928 | 189,884 |
| Vesting | 30 | 12,744 | 12,720 | 12,624 | 119,177 | 119,143 | 119,093 |

CU totals include accepted and rejected cases and the independent SPL
transfer used to test surplus. These are workload totals. PDA bump search
costs vary with addresses. The runner rejects a per-case CU increase even
when total CU falls. No cross-language comparison follows from this table.

| Program | #130 linked ELF SHA-256 |
| --- | --- |
| Escrow | `10a86adf9b967fb931e021817410a414aa4cedc795822c8c0c5f5531cd00afee` |
| Vault | `a4af78858f517958d5bc523a4056f347ef355171dbf5211bef8929dd5afc981f` |
| Vesting | `1015c67c85ba30b704f0c7b4ebf812d467334189fb6cb868fc10cec6931b9293` |
