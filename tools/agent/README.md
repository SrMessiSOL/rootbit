# Rootbit for MCP clients (experimental)

An agent can take one inline Rootbit program from source to an ELF, a
property check, a TypeScript client and a signed transaction in LiteSVM.
This is an experimental checkout. For the external SPL demo with RootScript,
use the [separate CLI and SDK workflow](../../interop/rootscript/README.md).
The MCP simulator accepts a smaller set of programs.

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
| `rootbit_verify` | Z3 report on decoded IR, including assumptions or a counterexample |
| `rootbit_client` | ABI and generated TypeScript as returned by the CLI |
| `rootbit_simulate` | Program status, committed accounts, measured compute units and fee in lamports |
| `rootbit_simulate_batch` | One signed transaction, committed state, first failure index, CU, fee and signed transaction digest |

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
and dynamic layouts are outside this simulator.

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
