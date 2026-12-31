<p align="center"><img src="site/logo.png" width="108" alt="Rootbit logo"></p>
<h1 align="center">Rootbit</h1>
<p align="center"><strong>Write it. Prove it. Run it.</strong></p>
<p align="center">A verification-first programming language for Solana</p>

Rootbit compiles account declarations, checked arithmetic, program-derived addresses (PDAs) and cross-program invocations (CPIs) directly to Solana sBPF. You can inspect the binary IR, read the emitted assembly and check supported state transitions with Z3.

[Language](LANGUAGE.md) · [Developer tools](V15.md) · [Verification](verified/README.md) · [Browser playground](https://rootbit.org/playground/) · [Escrow demo](apps/escrow/README.md)

## Developer Preview

[Run Door from the extracted ZIP](apps/door/README.md) with Python 3.13 and Node 24. Make and cancel reservations, check in guests and inspect signed LiteSVM receipts. The preview uses the same experimental compiler profile for the app and the tutorials.

[Install the preview and run your first program](PREVIEW.md) on Linux, macOS or Windows. The GitHub Actions package includes the compiler and project templates. Use Python and an empty virtual environment. After installation, try the following commands.

~~~sh
rootbit doctor
rootbit template counter demo
cd demo
rootbit test
rootbit build --profile experimental
rootbit certify counter.promise --profile experimental --against build/main.so
~~~

Expect `41 -> 42`, three rejected calls and a certificate for the exact ELF under the fixed-account assumptions. [The guide](PREVIEW.md) explains what each result means, how to change a case and how to use the compiler offline.

Next, [build a token vault](PREVIEW.md#6-build-a-token-vault), generate the
[TypeScript client](sdk/kit/preview/README.md) and try both settlement paths
in the [escrow app](apps/escrow/README.md). The same ZIP includes a
[VS Code extension](editor/README.md) and the vault, escrow and vesting sources.

## Choose a version

| Version | Where to start |
| --- | --- |
| Published stable compiler **v4.0.0** | [Download the release](https://github.com/SrMessiSOL/rootbit-tools/releases/tag/v4.0.0) or [follow the installation guide](https://rootbit.org/docs/). |
| **4.1 RC1** source | [`main`](https://github.com/SrMessiSOL/rootbit/tree/main) reports `4.1.0-rc.1`. Check [migration and compatibility](RC1.md), [tests](STATUS.md) and [language design](ARCHITECTURE.md). |
| **Consolidated experiment** | [`experiment/consolidate-language`](https://github.com/SrMessiSOL/rootbit/tree/experiment/consolidate-language) contains the compiler, verifier, SDK, MCP server and escrow app described below. See the [revision map](CONSOLIDATION.md). |

The experiment retains the RC1 version string. Record the commit when comparing builds. Each benchmark and verification claim applies to the revision and artifacts it identifies.

> [!WARNING]
> Rootbit is experimental and unaudited. Use trusted source and disposable test accounts. See [security boundaries](SECURITY.md) and the [review packet](REVIEW.md).

## Run the counter from the experimental checkout

Start in a fresh directory with Git and Python 3.10 or newer. The counter runs offline with the Python standard library. Calling `rootbit.py` selects the compiler in this checkout even if another version is installed.

~~~sh
git clone --single-branch --branch experiment/consolidate-language https://github.com/SrMessiSOL/rootbit.git
cd rootbit
python -B rootbit.py template counter demo
python -B rootbit.py test demo/src/main.root demo/tests/cases.json --profile experimental
python -B rootbit.py build demo/src/main.root --profile experimental -o demo/counter.so
~~~

The template writes the [counter](rb/templates/counter.root) and its own four cases. Expect one JSON result per case. Adding 1 to 41 produces 42 (status 0). The other cases reject zero (13), a missing signature (3) and overflow (11). The build writes the Solana ELF to `demo/counter.so`.

~~~text
program counter
input amount:u64
account state signer mut owned value:u64
require amount > 0
state.value = state.value + amount
accept
~~~

## Build an application

| Goal | Next step |
| --- | --- |
| Try an SPL token escrow | Download `Rootbit-Escrow-<commit>` from the [experimental Actions run](https://github.com/SrMessiSOL/rootbit/actions/workflows/sdk-proof-mcp.yml?query=branch%3Aexperiment%2Fconsolidate-language) and [open the standalone demo](apps/escrow/README.md). Demo mode uses unsigned transactions and in-tab state. The distributed app has no configured devnet program. |
| Build the escrow program | Use the [four escrow handlers](examples/custody/README.md) with `bundle --profile experimental`. The maker signs each step to open, pay before expiry or refund from expiry, then close and recover surplus. The older [`template escrow`](rb/templates/escrow.root) assumes initialized accounts and has a different two-action ABI. |
| Connect a TypeScript client | [Generate an IDL and SDK client](sdk/README.md), then [derive the PDA, create the associated token account and build the transaction with Solana Kit](sdk/kit/README.md). |
| Use an agent | [Connect the MCP server over stdio](tools/agent/README.md). Pass inline source and `"profile": "experimental"` to match the [CLI profile](scale/matrix/BUILD_PROFILE.md). |
| Start from RootScript | [Replay a signed SPL transfer](interop/rootscript/README.md) with the pinned upstream compiler, a generated Rootbit client and LiteSVM. |

Standalone builds keep their default policy unless you select a profile. For a reproducible experiment, compare manifests from the same sources and commit. See [integration and evidence](INTEGRATION.md).

## Verify a transfer

The [transfer example](verified/transfer.root) requires the sum of the two balances to remain unchanged on successful execution. Use a Python virtual environment for the optional Z3 dependency.

~~~text
invariant source.balance + destination.balance == old(source.balance) + old(destination.balance)
~~~

~~~sh
python -m pip install '.[verify]'
python -B rootbit.py verify verified/transfer.root --equivalence
~~~

Inspect the report for assumptions, instruction ranges and hashes before and after late optimization. The verifier checks supported instruction patterns and symbolic state transitions. It assumes correct runtime syscalls. Read [what the proofs cover](verified/README.md) before relying on them.

For a one-account decision, run `python -B rootbit.py certify scale/promises/decision.promise`.
The [promise checker](scale/PROMISES.md) compares the final sBPF with an independent
admission rule and post-state. A tie must lose. See [how to certify an exact experimental ELF](scale/PROFILE_PROMISES.md)
and the [50-program report](scale/matrix/PROMISES.md) for the scope of each result.

## Build and inspect

| Task | Command |
|---|---|
| Step through the counter | `python -B rootbit.py debug demo/src/main.root demo/tests/cases.json --case 0` |
| Inspect its assembly | `python -B rootbit.py build demo/src/main.root --emit asm -o demo/counter.asm` |
| Generate a TypeScript client | `python -B rootbit.py build demo/src/main.root --emit ts -o demo/counter.ts` |
| Generate a Rust client | `python -B rootbit.py build demo/src/main.root --emit rs -o demo/counter.rs` |
| [Check declared effects](scale/EFFECTS_CLI.md) on a linked ELF with Z3 | `python -B rootbit.py effects scale/effects/example.json` |
| Open the local playground | `python -B rootbit.py play` |

See [binary architecture](BINARY.md), [editor support](editor/README.md) and the [developer guide](V15.md). The standalone C++ backend supports a subset of the language.

## Compute benchmarks

[4.0 dashboard](https://rootbit.org/4.0/#compute) · [Experimental compiler measurements](scale/matrix/OPERAND_REUSE.md) · [Dispatch costs](scale/matrix/SCAN_PROFILE.md)

[Historical benchmark methods](CHALLENGE.md) · [Interactive dashboard](https://rootbit.org/benchmarks/#full)

**Rootbit 3.5** · [Full suite](https://rootbit.org/benchmarks/) and [verification](https://rootbit.org/verification/). The opt-in range build averages 139.963 CU over 140,000 accepted inputs. Its 8,392-byte ELF has linked acceptance and output proofs for all 14 finance operations under the [documented assumptions](compare/RANGE35.md).

**Same-input control** · [Quotient scaling and register reuse](compare/FUSED34.md) reduce the 14-operation mean from 161.498 to 147.563 CU and save 432 ELF bytes. See the [TypeScript adapters](sdk/README.md). The [signed settlement replay](compare/signed34.json) measures four actions across nine programs and a separate Rootbit liquidation. Micro studies retain the 2.6 baseline.

The [32-operation study](compare/README.md) replays 10,000 paired inputs per operation across ten implementations. The default compiler preserves diagnostics. The optional `--compact-errors` build merges internal error codes and shares return paths.

| 32 operations | Mean CU | P95 | Max | Mean ELF |
|---|---:|---:|---:|---:|
| Rootbit 2.6 default | 44.899 | 48 | 48 | 736 B |
| Rootbit 2.6 compact | 45.492 | 48 | 49 | 599 B |
| Handwritten sBPF | 46.739 | 49 | 50 | 603 B |

The historical v3.4 [14-operation comparison](compare/fused34-finance.json) uses 10,000 accepted inputs per operation across twelve implementations. Its synthetic workloads and pinned versions limit the conclusions to that study. See the [program matrix](scale/matrix/README.md) for the current experiments and [verification review](REVIEW48.md) for their limits.

[Open the Playground](https://rootbit.org/playground/) to compile, profile and download an ELF in your browser. Supported examples run in a local LiteSVM worker. Measured CU appear separately from estimated instruction counts. The dashboard reports LiteSVM measurements.

[TypeScript and IDL](sdk/README.md) · [Verification boundaries](verified/README.md#linked-arithmetic-in-21) · [Public CI](https://github.com/SrMessiSOL/rootbit/actions/workflows/benchmarks.yml)

### Integrated settlement (1.5)

The [randomized LiteSVM study](integrated/random/REPORT.md) measured nine implementations on 1,000 inputs per action. Each successful settlement checks a PDA and makes two direct token calls. Lower mean compute units (CU) are better.

| Implementation | Swap | Stake | Repay | Fill | Mean CU |
|---|---:|---:|---:|---:|---:|
| Rootbit 1.5 | 3,107.14 | 3,115.04 | 3,123.51 | 3,133.97 | **3,119.91** |
| Handwritten sBPF | 3,112.14 | 3,122.04 | 3,129.51 | 3,138.97 | 3,125.66 |

The 5.75 CU difference applies to the tested binaries and preinitialized states. Independent reproduction is pending. The [fixed suite](integrated/REPORT.md) uses a different input distribution.

[Interactive dashboard](https://rootbit.org/) · [Method and reproduction](integrated/README.md) · [Input fixtures](integrated/random/cases.csv) · [Raw measurements](integrated/random/results.csv)

## Development

For an array bounds example, run `python -B rootbit.py test examples/v24/portfolio.root examples/v24/portfolio.json` or try **Checked portfolio** in the [playground](https://rootbit.org/playground/). Set the index to 4 to trigger the bounds check. The [differential test](compare/differential.sh) compares optimized and unoptimized execution against a reference model and requires the [benchmark toolchain and Cargo cache](compare/README.md).

~~~sh
python3 tools/bootstrap.py
python3 -m unittest discover -s tests
bash verified/reproduce.sh
~~~

For the full local checks, run `bash tools/check.sh` with the benchmark toolchains installed.

[Contributing](CONTRIBUTING.md) · [Release history](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](notices)
