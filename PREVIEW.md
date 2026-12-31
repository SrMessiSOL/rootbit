# Rootbit Developer Preview

Build a Solana counter, check four outcomes and verify the compiled program. You need Python with pip and venv. The walkthrough uses disposable local data. You can leave your wallet disconnected.

## Get the preview

Already extracted the archive? Start at step 1.

From [GitHub Actions](https://github.com/SrMessiSOL/rootbit/actions?query=workflow%3A%22Rootbit+Developer+Preview%22+branch%3Aexperiment%2Fconsolidate-language), open a **successful** Rootbit Developer Preview run for the revision you want. Sign in to GitHub and download `Rootbit-Developer-Preview-<commit>` under Artifacts. Extract it into an empty directory and open a terminal there. Check the commit in `preview.json` and the wheel digest against the run summary. The archive includes a pure Python wheel, pinned requirements and checksums. Artifacts expire. A new run of the [workflow](https://github.com/SrMessiSOL/rootbit/blob/experiment/consolidate-language/.github/workflows/developer-preview.yml) can rebuild the package from a pinned checkout.

## 1. Install in an isolated directory

Use Python 3.13 on Linux x64, Windows x64 or macOS on Apple Silicon. The workflow also exercises Python 3.10 on Linux. The solver is the only additional download needed for the full walkthrough.

**Linux and macOS**

~~~sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt
rootbit doctor
~~~

**Windows PowerShell**

~~~powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt
rootbit doctor
~~~

If activation is unavailable, run `.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r requirements.txt` and `.\.venv\Scripts\rootbit.exe doctor`. Use that executable for the commands below. Inside `demo`, the relative path becomes `..\.venv\Scripts\rootbit.exe`.

Check that doctor shows the Developer Preview commit from `preview.json` and Z3 4.13.4. The compiler keeps the 4.1 RC1 language version. The preview wheel carries its own commit in the package version. A missing preview commit usually means your shell reached a different installation.

**Offline option.** In a fresh activated environment use `python -m pip install --no-index --require-hashes -r offline.txt`. The counter runs and builds offline. To complete step 4, return to the extracted directory when online and install `requirements.txt` in that environment.

## 2. Create a counter

~~~sh
rootbit template counter demo
cd demo
~~~

Open `src/main.root`. The account must sign, be writable and belong to the executing program. Its value and the input amount are unsigned 64-bit integers.

~~~text
program counter
input amount:u64
account state signer mut owned value:u64
require amount > 0
state.value = state.value + amount
accept
~~~

## 3. Run the cases and build

~~~sh
rootbit test
rootbit build --profile experimental
~~~

The test command reads `tests/cases.json` and uses the shared experimental profile. Look for `state.value 41 -> 42` and `4 cases passed`. Each rejection must preserve the original value.

| Case | Expected result |
| --- | --- |
| Add 1 to 41 | 42, status 0 |
| Add zero | 41, status 13 |
| Missing signature | 41, status 3 |
| Add 1 to the largest u64 | 18446744073709551615, status 11 |

The build writes a Solana ELF to `build/main.so`. The project test command is an offline simulator for supported fixed accounts. GitHub Actions separately replays this ELF in LiteSVM with signed transactions, including a two-instruction rollback.

## 4. Check the actual binary

~~~sh
rootbit certify counter.promise --profile experimental --against build/main.so
~~~

Open `counter.promise` next to the source directory. It declares the layout, the conditions for success and the exact next value. The CLI rebuilds from source, requires byte equality with the supplied ELF and checks it against this contract. Look for `"status": "proved"` and three claims.

| Claim | Meaning for this counter |
| --- | --- |
| OnlyIf | Success requires the declared account permissions, a positive increment and a sum that fits in u64. |
| Works | Every eligible call succeeds under the stated assumptions. |
| Effect | The new value equals the previous value plus the increment. |

The scope assumes a correctly serialized account, sufficient compute and the modeled VM. The solver does not prove exact error codes, fees, transaction rollback or deployment safety. Those behaviors have separate execution tests.

## 5. Make it your own

In the first row of `tests/cases.json`, change the input amount from 1 to 2. Run `rootbit test` with the old expectation. It should identify the first case and show 43 instead of 42. Set the expected value to 43 and run again. Only the test data changed. If you edit `src/main.root`, rebuild before certifying.

For per-case JSON, use `rootbit test src/main.root tests/cases.json --profile experimental`. Run `rootbit build --profile experimental --emit idl` to inspect the client interface in `build/main.idl`.

The [integration guide](https://github.com/SrMessiSOL/rootbit/blob/experiment/consolidate-language/INTEGRATION.md) covers the SDK, MCP and escrow example. See [verification scope](https://github.com/SrMessiSOL/rootbit/blob/experiment/consolidate-language/REVIEW48.md) before extrapolating from this example. The preview is experimental and unaudited. Do not fund test accounts or supply production keys.
