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

Check that the ELF digests agree. The quote should become 1,994. Repeat
with amount 1,000,001. Status 13 should leave the quote at 1 and charge the
synthetic fee. Lowering the stated bound from 997,000,000 to 996,999,999
should produce a counterexample. A source without proof obligations returns
an inconclusive result. A proof concerns the specified IR properties and
assumptions. Comparing digests only establishes which bytes were tested.

For compiler operations, check `ok` first. A simulation with `ok=true`
can still report a program rejection. Only `status=0` indicates success.
Use a JSON client that preserves integer precision for large u64 values.
The simulator uses a fresh bank and deterministic public fixture keys.
Supply exactly the declared physical u8/u64 fields on fixed data accounts,
with mut, signer and owned flags as applicable. Accounts start with one
billion lamports. CPI, PDA, aliases, remaining accounts, external calls
and dynamic layouts are outside this simulator.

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
