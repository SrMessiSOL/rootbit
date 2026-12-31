<p align="center"><img src="site/logo.png" width="108" alt="Rootbit logo"></p>
<h1 align="center">Rootbit</h1>
<p align="center"><strong>Write it. Prove it. Run it.</strong></p>
<p align="center">A verification-first programming language for Solana</p>

**Experimental builds** · [Use one profile in the CLI, MCP and benchmarks](scale/matrix/BUILD_PROFILE.md) · [Certify the exact ELF](scale/PROFILE_PROMISES.md) · [Compare dispatch costs](scale/matrix/SCAN_PROFILE.md)

<p align="center"><a href="https://github.com/SrMessiSOL/rootbit-tools/releases/tag/v4.0.0">Compiler v4.0.0</a> · <a href="CHANGELOG.md">Historical releases</a> · <a href="LANGUAGE.md">Language</a> · <a href="V15.md">Developer tools</a> · <a href="verified/README.md">Verification</a> · <a href="https://rootbit.org/4.0/#compute">Benchmark dashboard</a></p>

**Rootbit 4.1 RC1** | [Migration and review](RC1.md) | [Changes and tests](STATUS.md) | [Language design](ARCHITECTURE.md)

**Experimental branch** · [Run a signed transfer with RootScript and TypeScript](interop/rootscript/README.md) · [Connect an MCP client](tools/agent/README.md) · [Sign with Solana Kit](sdk/kit/README.md) · [Review compiler measurements](scale/matrix/OPERAND_REUSE.md)

This source candidate reports `4.1.0-rc.1`. The published compiler linked above remains 4.0.0. Check [compatibility limits](RC1.md) before rebuilding a program. Historical benchmark results and verification claims apply only to the builds that produced them.

Rootbit compiles account declarations, checked arithmetic, program-derived addresses (PDAs) and cross-program invocations (CPIs) directly to Solana sBPF. You can inspect the binary IR, read the emitted assembly and check supported state transitions with Z3.

With Z3, run `python rootbit.py effects scale/effects/example.json` to [check declared fixed fields, record writes and retirement effects](scale/EFFECTS_CLI.md) in a linked ELF. The report identifies the exact bytes and the limits of each check. The candidate wheel and zipapp support the same command. Use `rootbit effects` with the locally installed candidate.

For a one-account decision, run `python rootbit.py certify scale/promises/decision.promise`.
The [promise checker](scale/PROMISES.md) compares the final sBPF with an independent
admission rule and post-state. A tie must lose. The [50-program report](scale/matrix/PROMISES.md)
separates proofs about specific images from signed execution samples and open obligations.

[Install Rootbit and try checked fee limits](https://rootbit.org/docs/) or try **Checked portfolio** in the [playground](https://rootbit.org/playground/). Step through a checked array write and inspect the registers, then change the index to 4 to trigger the bounds check. See the [language guide](LANGUAGE.md#checked-data-and-functions-in-24).

```sh
python3 rootbit.py test examples/v24/portfolio.root examples/v24/portfolio.json
bash compare/differential.sh
```

The differential test needs the [benchmark toolchain and Cargo cache](compare/README.md). It checks one portfolio fixture against a reference model with and without optimizations.

> [!WARNING]
> Rootbit is experimental and unaudited. Use trusted source and disposable test accounts. See [security boundaries](SECURITY.md) and the [review packet](REVIEW.md).

## First program

From the repository root, use a Python 3.10+ virtual environment. The verification extra installs Z3.

~~~sh
python3 -m pip install '.[verify]'
rootbit template counter demo
rootbit test demo/src/main.root examples/counter_cases.json
rootbit build demo/src/main.root --emit asm
~~~

The [counter](rb/templates/counter.root) requires a positive increment and a writable, program-owned account that signed the transaction. The test suite covers success, zero input, missing authorization and overflow.

~~~text
program counter
input amount:u64
account state signer mut owned value:u64
require amount > 0
state.value = state.value + amount
accept
~~~

## Verify a transfer

The [transfer example](verified/transfer.root) requires the sum of the two balances to remain unchanged on successful execution.

~~~text
invariant source.balance + destination.balance == old(source.balance) + old(destination.balance)
~~~

~~~sh
rootbit verify verified/transfer.root --equivalence
~~~

Inspect the report for assumptions, instruction ranges and hashes before and after late optimization. The verifier checks supported instruction patterns and symbolic state transitions. It assumes correct runtime syscalls. Read [what the proofs cover](verified/README.md) before relying on them.

## Build and inspect

| Task | Command |
|---|---|
| Compile a swap to ELF | `rootbit build integrated/swap.root` |
| Generate a TypeScript client | `rootbit build integrated/swap.root --emit ts` |
| Generate a Rust client | `rootbit build integrated/swap.root --emit rs` |
| Step through local test cases | `rootbit debug demo/src/main.root examples/counter_cases.json` |
| Open the local playground | `rootbit play` |

See [binary architecture](BINARY.md), [editor support](editor/README.md) and the [developer guide](V15.md). The standalone C++ backend supports a subset of the language.

## Compute benchmarks

[Enter the community benchmark challenge](CHALLENGE.md) · [Interactive dashboard](https://rootbit.org/benchmarks/#full)

**Rootbit 3.5** · [Full suite](https://rootbit.org/benchmarks/) and [verification](https://rootbit.org/verification/). The opt-in range build averages 139.963 CU over 140,000 accepted inputs. Its 8,392-byte ELF has linked acceptance and output proofs for all 14 finance operations under the [documented assumptions](compare/RANGE35.md).

**Same-input control** · [Quotient scaling and register reuse](compare/FUSED34.md) reduce the 14-operation mean from 161.498 to 147.563 CU and save 432 ELF bytes. See the [TypeScript adapters](sdk/README.md). The [signed settlement replay](compare/signed34.json) measures four actions across nine programs and a separate Rootbit liquidation. Micro studies retain the 2.6 baseline.

The [32-operation study](compare/README.md) replays 10,000 paired inputs per operation across ten implementations. The default compiler preserves diagnostics. The optional `--compact-errors` build merges internal error codes and shares return paths.

| 32 operations | Mean CU | P95 | Max | Mean ELF |
|---|---:|---:|---:|---:|
| Rootbit 2.6 default | 44.899 | 48 | 48 | 736 B |
| Rootbit 2.6 compact | 45.492 | 48 | 49 | 599 B |
| Handwritten sBPF | 46.739 | 49 | 50 | 603 B |

The historical v3.4 [14-operation comparison](compare/fused34-finance.json) uses 10,000 accepted inputs per operation across twelve implementations. Rootbit still leads the previous ten rivals on all 140,000 inputs. Crust averages 154.334 CU and leads on 28,123 paired cases. Rootbit has the smallest full ELF at 8,840 bytes. These are synthetic workloads. See the [challenge](CHALLENGE.md) to contribute a port.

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

~~~sh
python3 tools/bootstrap.py
python3 -m unittest discover -s tests
bash verified/reproduce.sh
~~~

For the full local checks, run `bash tools/check.sh` with the benchmark toolchains installed.

[Contributing](CONTRIBUTING.md) · [Release history](CHANGELOG.md) · [MIT license](LICENSE) · [Third-party notices](notices)
