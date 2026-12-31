# Rootbit for MCP clients (experimental)

An agent can take one inline Rootbit program from source to an ELF, a
property check, a TypeScript client and a signed transaction in LiteSVM.
This is an experimental checkout. The [RootScript workflow](../../interop/rootscript/README.md)
also exercises a bounded classic SPL Token fixture via MCP and Kit.

## Connect over stdio

Use a trusted checkout in a fresh Python 3.13 virtual environment. Install
the checkout with `python -m pip install '.[mcp]'`. Configure the client to
launch the installed `rootbit` executable with the single argument `mcp`.
For example, replace the path below with the absolute path in that environment.

```json
{
  "mcpServers": {
    "rootbit": {
      "command": "/absolute/path/to/venv/bin/rootbit",
      "args": ["mcp"]
    }
  }
}
```

To use a source checkout with dependencies already installed, launch its
Python with `-B /absolute/path/to/rootbit.py mcp`. The optional SDK stays
outside the ordinary CLI import path. CI uses the pinned Linux wheels in
`tools/security/{litesvm,distribution,mcp}.lock`.

## Select the shared build

Pass `"profile": "experimental"` to compile, client, verify and simulation calls
for the same source. Compare their `build_manifest` with the CLI's
[`--profile experimental`](../../scale/matrix/BUILD_PROFILE.md) JSON output.
Omitting the option keeps the previous behavior. Selecting a build profile
does not extend the simulator's account layouts or the IR verifier's domain.

## Try one program

Ask the agent to call `rootbit_example`, use its exact source with the next
three tools, and pass the whole example to `rootbit_simulate`.

| Tool | Evidence |
| --- | --- |
| `rootbit_example` | Inline bounded quote, amount 2, initial quote 1 |
| `rootbit_compile` | IR and ELF SHA-256, ELF bytes, static cost profile, optional ELF via `include_elf` |
| `rootbit_bundle` | Linked checked ELF manifest and per-selector ABI and TypeScript bindings for inline `routes` |
| `rootbit_verify` | Z3 report on decoded IR, including assumptions or a counterexample |
| `rootbit_certify` | Independent inline promise on a rebuilt experimental ELF matching a supplied SHA-256 |
| `rootbit_client` | ABI and generated TypeScript as returned by the CLI |
| `rootbit_simulate` | Program status, committed accounts, measured compute units and fee in lamports |
| `rootbit_simulate_batch` | One signed transaction, committed state, first failure index, CU, fee and signed transaction digest |
| `rootbit_simulate_spl` | Classic SPL Token transfer fixture, CPI amounts, committed balances, fee and failure index |

Check that the ELF digests agree. The quote should become 1,994. Repeat
with amount 1,000,001. Status 13 should leave the quote at 1 and charge the
synthetic fee. Lowering the stated bound from 997,000,000 to 996,999,999
should produce a counterexample. A source without proof obligations returns
an inconclusive result. A proof concerns the specified IR properties and
assumptions. Comparing digests only establishes which bytes were tested.

For compiler operations, check `ok` first. A simulation with `ok=true`
can still report a program rejection. Only `status=0` indicates success.
The simulator uses a fresh bank and deterministic public fixture keys.
Supply exactly the declared physical u8/u64 fields on fixed data accounts,
with mut, signer and owned flags as applicable. Accounts start with one
billion lamports. CPI, PDA, aliases, remaining accounts, external calls
and dynamic layouts are outside the two scalar simulation tools.

## Build a linked program

For a multi-instruction program pass `routes` as a list of objects with an
integer `tag` and inline `source` each. The experimental bundle tool sorts
unique byte selectors, requires a leading u8 input and supports fixed
account lists. Pass `include_elf: true` for the image. Compare its SHA-256
to `build_manifest.elf_sha256`. The combined source request is limited to
16 KiB of serialized route data. The [custody example](../../examples/custody/README.md)
drives this tool over stdio, signs the generated instructions independently
of the server and submits them to a disposable LiteSVM bank.

## Check the exact experimental binary

1. Call `rootbit_compile` with the [counter](../../scale/matrix/simple/counter.root)
   as inline source and `profile: "experimental"`.
2. Call `rootbit_certify` with that same source, the full text of the
   [counter promise](../../scale/promises/counter.promise) in `promise`, and
   the ELF hash from step 1 in `expected_elf_sha256`. The source line in the
   promise is just a label. The tool never opens the named file.
3. Compare the two manifests and check `verification.status` and
   `verification.scope`. The obligations cover necessary and sufficient
   conditions for success and the specified effects on successful exits
   under the modeled ABI. A false effect is refuted. A stale hash, unsupported
   instruction or proof limit cannot count as a proof.

This tool requires the experimental build. A promise is an independent
specification and must itself be reviewed. The signed SPL examples below
are execution tests with no claim of a general CPI or rollback theorem.

## Reproduce a classic token transfer

Use the generated `token-transfer.root` from the Kit artifact as inline
`source`. Call `rootbit_simulate_spl` with `profile: "experimental"` and
`amounts: ["3", "4"]`. The two initial balances of 7 and 5 become 0 and
12. With `["6", "2"]` the second call fails. The token accounts retain
their initial balances and the payer still pays for two signatures.
The CPI trace records attempted transfers, including a failed invocation.

The test bank accepts one to eight decimal u64 amounts and a fixed ABI.
In order it expects the classic SPL program, two writable token accounts
and one signer. The keys and initial state match the
[RootScript example](../../interop/rootscript/check.py). Keys are public
test data. No RPC, user credentials, supplied binaries, Token-2022,
delegation, wallet signing or arbitrary call targets are supported here.

## Preserve u64 amounts in JavaScript

Both simulation tools default to JSON integers. For clients using JavaScript
numbers, pass `field_encoding: "decimal"`. Supply **every** input and account
field (u8 and u64) as an unsigned decimal string, using `"0"` for zero.
Leading zeros, separators, signs, mixed encodings and values outside the
declared width are rejected before signing. Returned account fields are
also strings. Status, fees, CU, count and the optional failure index keep
their original types.

```js
const amount = 9_007_199_254_740_993n
const args = {
  source, // the counter below
  field_encoding: 'decimal',
  instructions: [{ amount: amount.toString() }],
  accounts: { state: { value: '0' } },
}
// Pass args to rootbit_simulate_batch, then read the committed value as
// BigInt(result.structuredContent.accounts.state.value) after checking status.
```

Start with a string or bigint. Converting an already rounded Number to a
string cannot recover lost digits. The [Node client](../kit/decimal.mjs)
replays the same Kit transactions over stdio using this encoding.

## Simulate one atomic transaction

Call `rootbit_simulate_batch` with the source, an ordered list of one to
eight input objects and one initial account snapshot. Each instruction
runs the same program with the same account list. All input objects must
match the declared fields. Validation covers the entire list before the
transaction is submitted to the local bank. The signed transaction must
fit within 1,232 bytes.

```json
{
  "source": "program counter\ninput amount:u64\naccount state signer mut owned value:u64\nrequire amount > 0\nstate.value = state.value + amount\naccept\n",
  "instructions": [{"amount": 2}, {"amount": 0}],
  "accounts": {"state": {"value": 7}}
}
```

The first instruction increments the value to 9. The second rejects with
`status=13` and `failed_index=1`, so the committed value is still 7. Change
the second amount to 3 and the committed value is 12, with `status=0` and
`failed_index=null`. Both transactions pay the two-signature fee once.
The zero-based failure index identifies the first program error. The
`count` field includes all submitted instructions, even those after a
failure. The `transaction_sha256` field hashes the serialized signed
transaction. It does not cover the initial account contents or the ELF.
Check the account snapshot and `elf_sha256` separately when replaying.

The fixture programs use 32 bytes of 92 as program ID, 32 zero bytes as
the payer seed and 32 copies of the one-based declaration index as each
account seed. These values are public test data. Never fund them. Every
request starts with a new LiteSVM bank and its latest blockhash.

## Limits and evidence

Use trusted source in a disposable environment. The server does not expose
file paths, shell commands, network deployment, wallet operations or
submission of arbitrary ELF. Each operation gets a fresh subprocess with
a 20-second timeout. Linux also applies CPU and address-space limits.
These limits do not provide a sandbox. Compiler requests allow 16 KiB of
source, 48 KiB total and 256 KiB of serialized result.

[GitHub Actions](../../.github/workflows/sdk-proof-mcp.yml) drives the CLI
from a separate working directory with an independent JSON-RPC client.
Source, the Python zipapp and the installed console script must return
identical reports, including measured CU and verification outcomes.
The `mcp-<commit>` artifact includes the round trip and negative checks.
`check_vm.py` covers multi-account rollback, rejected layouts and malformed
inputs separately. No RPC endpoints, wallet credentials or real assets are
needed.

The [Kit test](../kit/roundtrip.py) uses the official Python MCP client to
generate TypeScript, then checks the [Kit example](../../sdk/kit/README.md)
against batch simulation for the same inputs. Keys stay in the test fixtures.
