# Rootbit Developer Preview

Build a Solana counter, check four outcomes and verify the compiled program. You need Python with pip and venv. The walkthrough uses disposable local data. You can leave your wallet disconnected.

## Get the preview

Use the [successful CI builds for this branch](https://github.com/SrMessiSOL/rootbit/actions?query=workflow%3A%22Rootbit+Developer+Preview%22+branch%3Aexperiment%2Fnative-layouts). Choose the revision and download the `Rootbit-Developer-Preview-<commit>` artifact. Extract into an empty directory. Start at step 1 for a counter, or try the interactive app first. The older [versioned preview](https://github.com/SrMessiSOL/rootbit/pull/133) predates the new tests and SDK.

## Run Door without cloning Rootbit

Use Python 3.13 with pip and venv, Node.js 24 with npm and an internet connection. Open your terminal in the extracted directory containing `preview.json`. Run `python3 start.py` on Linux and macOS or `py -3.13 start.py` on Windows. Open http://127.0.0.1:8787/ once the server is ready.

Reserve two places, try a third, cancel one and check in a guest. Inspect a signed transaction in Activity. A temporary local LiteSVM bank signs for all roles. Press Ctrl+C to stop. The Door walkthrough covers the three handlers and replay command. Open `door/README.md` in the archive or [read it in the repository](https://github.com/SrMessiSOL/rootbit/blob/experiment/native-layouts/apps/door/README.md).

## Rebuild or retrieve a CI artifact

From [GitHub Actions](https://github.com/SrMessiSOL/rootbit/actions?query=workflow%3A%22Rootbit+Developer+Preview%22+branch%3Aexperiment%2Fnative-layouts), open a **successful** Rootbit Developer Preview run for the revision you want. Sign in to GitHub and download `Rootbit-Developer-Preview-<commit>` under Artifacts. Extract it into an empty directory and open a terminal there. Check the commit in `preview.json` and the wheel digest against the run summary. The archive includes a pure Python wheel, pinned requirements and checksums. Artifacts expire. A new run of the [workflow](https://github.com/SrMessiSOL/rootbit/blob/experiment/native-layouts/.github/workflows/developer-preview.yml) can rebuild the package from a pinned checkout.

## 1. Install in an isolated directory

Use Python 3.13 on Linux x64, Windows x64 or macOS on Apple Silicon. The workflow also exercises Python 3.10 on Linux. Only certification needs Z3. The TypeScript walkthrough in step 7 uses Node 24 and npm. To try the escrow immediately, open `Rootbit-Escrow.html` in Chrome and follow step 8.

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

To repeat the first two cases, run `rootbit test --through 2`. A failure
prints the case name, what differed and a command to reproduce the first
failure. Remove `--through` for the complete run.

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

## 6. Build a token vault

Return to the extracted directory. The `vault` folder holds three short
handlers. The maker signs one deposit of classic SPL tokens and each
withdrawal. A separate payer covers transaction fees. The maker can recover
rent once the recorded balance is zero. Use only disposable accounts.

~~~sh
cd ..
cd vault
rootbit bundle
rootbit bundle --check
~~~

Read `0_open.root`, then `1_pay.root`. Find the checks on the maker,
the custody account and the destination. Look for error 7004 when the
withdrawal exceeds the balance. In `3_close.root`, the same error protects
outstanding deposits. Amounts are raw token units.

`Rootbit.bundle.json` maps names to selectors and files and selects the
shared experimental profile. The CLI emits `build/program.so`, a manifest,
an IDL and TypeScript for each handler, and `build/index.ts`. The index
provides typed calls with the selector already set. Run `rootbit bundle --check`
to compare every generated file with a fresh in-memory build. If you edit a
handler, use `rootbit bundle -o next` to inspect the new output separately.
The CLI preserves an existing build. The example client imports `build/`.

In a CI archive from this branch, install the VM dependencies from the
archive root and run the signed transaction suite. Previously published
archives retain their original commands and examples.

~~~sh
cd ..
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt -r tools/security/litesvm.lock
cd vault
rootbit test --vm litesvm
~~~

Open `tests/litesvm.json` and find the transaction with two withdrawals.
The second withdrawal fails with 7004. The next transaction spends tokens
from the original balance. Try the same command in the archive's `airdrop`
folder for individual claims. See `LITESVM.md` for the suite format.
The separate `rootbit template vault` command uses a single handler and
preloaded accounts with a different ABI.

### Test an existing client

For an Anchor caller, `rootbit bundle` can preserve selected validation
error numbers. The last section of `LITESVM.md` explains the `errors` map.
`sdk/borsh.ts` covers variable-length strings and vectors on the TypeScript
side. See `interop/anchor_port/BORSH.md` for the wire format and limits.
The program must also support the layout.

For the wallet version of the airdrop, use the separate
`airdrop-wallet-<commit>` artifact of the same successful run. Read
`evidence/scale.json` for the measured campaign sizes. Only use the
disposable demo accounts.

### Try a variable-length instruction

From the extracted archive, open `guestbook`. Run `rootbit bundle`, `rootbit bundle --check` and `rootbit test --vm litesvm`. The generated client encodes a visitor and up to three tags. The linked program validates UTF-8 byte lengths before writing the visit count. The two-call test demonstrates rollback when a second visitor uses a stale count. See `guestbook/README.md` for the exact scope of the bounded Borsh subset.

## 7. Generate and use a Kit client

From the vault folder, run the following with Node 24. The pinned dependencies
include @solana/kit 8.7.0. The install needs registry access.

~~~sh
cd client
npm ci --ignore-scripts --no-audit --no-fund
npm run check
node demo.ts
~~~

The demo prints the addresses and bytes for a deposit of 100 units, withdrawals
of 25 and 75, and closure. It builds messages offline. In `vault.ts`,
follow `instructions.withdraw` to the generated index. The SDK adapter
converts the ordered account permissions to Kit roles. See `client/README.md`
inside the vault folder for the complete transaction example.

To execute the signed cases on Linux x64 with Python 3.13, return from
`vault/client` to the extracted directory and use the pinned LiteSVM wheels.
The report path must be new.

~~~sh
cd ../..
python -m pip install --only-binary=:all: --require-hashes -r tools/security/litesvm.lock
python -I -B tools/preview/vault_replay.py vault vault-replay.json
~~~

Look for eight transactions. A failed deposit must leave both new accounts
absent. After withdrawing 25, a transaction that withdraws 15 then 61 must
leave all 75 units in custody. A missing maker signature and an overdraft
also leave the balance intact. Final closure returns both rents.

## 8. Try both escrow outcomes

Open `Rootbit-Escrow.html` in Chrome. Stay in **Demo**. Review the deposit,
simulate, confirm and use **Pay recipient** before expiry. Close the escrow.
Reset from **Demo wallet**, deposit again and use **Advance demo to expiry**.
Refund to the maker and close. This offline walkthrough uses no wallet or RPC.
The maker authorizes payment to the fixed beneficiary before expiry and
can refund from the first expiry slot. Settlement always needs a transaction.

From the extracted directory, compare the escrow and vesting programs.

~~~sh
cd escrow
rootbit bundle
cd ../vesting
rootbit bundle
cd ..
~~~

The Preview workflow builds the app using clients from the installed CLI.
It checks the wallet flow separately in Chrome with disposable Wallet Standard
signers and intercepted RPC, then executes those signed bytes in LiteSVM.
The distributed HTML has no configured deployment and cannot submit a transaction.

## 9. Edit a program in VS Code

Install the included VSIX using **Extensions → Install from VSIX**. Set
`rootbit.compiler` to the full path of the virtual environment's executable
and reload the window. Open a trusted project. In the counter, change
`state.value` on the left of the assignment to `state.vlaue`. Check the
suggestion, restore the field, then type `state.` to list the available
fields. See `EDITOR.md` in the ZIP for setup and limits.

The [integration guide](https://github.com/SrMessiSOL/rootbit/blob/experiment/native-layouts/INTEGRATION.md) covers the SDK, MCP and escrow example. See [verification scope](https://github.com/SrMessiSOL/rootbit/blob/experiment/native-layouts/REVIEW48.md) before extrapolating from this example. The preview is experimental and unaudited. Do not fund test accounts or supply production keys.
