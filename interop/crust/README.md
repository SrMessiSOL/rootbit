# Crust ABI v2 receipt replay

[Issue #27](https://github.com/SrMessiSOL/rootbit/issues/27) asks whether
the two tools encode the same vault instruction. The contract is 41 bytes
without a discriminator. An unsigned little-endian u64 amount starts at
offset 0, a u8 bump at 8 and a 32-byte owner key at 9. The authority signs
and is writable, the delegate signs, the vault is writable and the mint is
read-only. The vault account stores its holder at offset 9.

[The input file](https://github.com/SrMessiSOL/rootbit-dev/blob/689eaa5754409e560cdfce53517d835b8b3c326a/protocols/rootbit-abi-1/peer-inputs.json)
provides 32 cases. The [pinned Crust v2 directory](https://github.com/Solizardking/Crust/tree/aba309255f0a7966a507b225a27e0319a7649fd6/fixtures/rootbit-abi-1/v2)
contains TypeScript and Rust JSON receipts from [Crust #193](https://github.com/Solizardking/Crust/pull/193).
The peer identifies its client revision as `59d7e23ff6a6531e5564eb65a6ed68963682684c`.
The replay downloads only JSON and checks the Git blob IDs before parsing.
It builds [the local fixture](vault.root) with the experimental profile.
The commitment to the original v2 manifest includes its trailing newline.

## GitHub Actions

Run in a disposable Ubuntu checkout with Python 3.13, Node 24 and Git.

```sh
python -m pip install --no-deps --only-binary=:all: --require-hashes -r tools/security/litesvm.lock
python -m pip install --no-deps --only-binary=:all: --require-hashes -r tools/security/mcp.lock
python -B -m interop.crust.check "$RUNNER_TEMP/crust"
node interop/crust/audit-inputs.mjs "$RUNNER_TEMP/crust"
python -B -m interop.crust.draft2 "$RUNNER_TEMP/crust"
```

* **Encoding.** Compare a separately written Python model with the generated
  Rootbit TypeScript client and both peer receipts. Require identical arguments
  in order, complete wire bytes, names, keys, boolean privileges, errors and
  manifest digest. Six altered receipts must fail. The result covers the
  supplied vectors only. It does not execute the Crust clients or validate
  other ABI types, Anchor prefixes, PDA derivation or runtime parity.
* **Rootbit execution.** Sign with disposable keys in place of the repeated
  fixture bytes. Keep all 32 payloads and account privileges. Test the
  generated ELF against a full u64 balance. The four zero amounts must fail
  with code 18. The other 28 must debit exactly the requested amount. Three
  additional transactions check an unauthorized holder (16) before a zero
  amount, insufficient funds (17), and rollback after the second debit fails
  (17). Compare all four accounts, fees, calls and the first failing index.
  The program does not authenticate the owner or bump inputs. It is a
  serialization fixture only.

The output directory includes the inputs, both peer receipts, the generated
client and IDL, ELF, `rootbit.json` receipt and `report.json` with the checkout,
tool versions, hashes, mutation labels and separate execution observations.

## Draft 2 controls from rootbit-dev

The [original receipt and source](https://github.com/SrMessiSOL/rootbit-dev/tree/b6f80ebcb9edcb0d93bb168b13f4a65561209752/protocols/rootbit-abi-1)
are the baseline for [issue #2](https://github.com/SrMessiSOL/rootbit-dev/issues/2).
The [supplemental data](https://github.com/SrMessiSOL/rootbit-dev/tree/689eaa5754409e560cdfce53517d835b8b3c326a/protocols/rootbit-abi-1)
provide the inputs, receipt schema and runtime vectors. The job fetches
only blob-pinned JSON. The reviewed [Draft 2 fixture](draft2.root) comes
from the baseline under the [same MIT license](../../LICENSE). It exercises
the ABI only. An instruction argument alone cannot authenticate a depositor.

The separate `draft2/` artifact directory contains three reports.

| Report | Required observations |
| --- | --- |
| `encoding.json` | The 32 distinct inputs reproduce the baseline in order. Both generated Rootbit clients and both pinned Crust receipts must satisfy JSON Schema Draft 7 and match the original expected values exactly. Eight schema mutations and four comparison mutations must fail. |
| `runtime.json` | Eleven signed LiteSVM transactions against the Draft 2 ELF check amount first, then holder against the instruction owner, then funds. Verify exact custom errors, balances, full account effects, fees and inner calls. |
| `entry.json` | Starting from the successful partial withdrawal, change one account or input condition per transaction. Record invocation, raw outcome and complete vault bytes. Require rejection for E01–E07, E09 and E11. Record decoder policy for E08, E10 and E12. |

The 35-case pilot below authenticates the signing authority first.
It has its own ELF and receipts. Neither the eleven Draft 2 vectors nor
the twelve entry observations count toward an independent Crust replay.
The job consumes Crust's saved Rust and TypeScript outputs. It does not
build those clients or run a Crust VM.

## Rootbit × Crust runtime pilot

**Status.** The agreed pilot covers 35 signed transactions. Cross-project
execution results remain pending until Crust independently runs the cases.
The existing Rust and TypeScript receipts cover encoding only.

The Actions artifact `crust-<commit>` contains the following files.

| File | Purpose |
| --- | --- |
| `pilot-inputs.json` | The ordered cases with signed transaction bytes and pre-execution account snapshots. Hash the exact bytes, including the final LF. |
| `vault.so` | The single Rootbit ELF used by both runners. Check its SHA-256 against `elf_sha256`. |
| `peer-inputs.json` and `vault.json` | Original ABI fixture and manifest. Their SHA-256 digests appear in the pilot inputs. |
| `runtime-rootbit.json` | Rootbit's observed results in the shared receipt format. |
| `report.json` | Provenance, tool versions, CU observations and negative controls. |
| `input-audit.json` | Signed message decoding, both peer comparisons and predicted outcomes before looking at runtime results. |

### Check the input before running either VM

The [input audit](audit-inputs.mjs) pins the original
[35-case pilot](https://github.com/SrMessiSOL/rootbit/issues/27#issuecomment-8242761797)
and both v2 encoding receipts. It uses only Node 24 built-ins and reads no
runtime result. In the extracted Actions directory run this command.

```sh
node audit-inputs.mjs .
```

Expect 35 signed messages, 36 instructions, 70 signature checks and ten
rejected changes. The parser checks roles and privileges on the exact
signed bytes, with fixture keys replaced by disposable account addresses.
It independently calculates expected debit outcomes for this one fixed
legacy layout. The last transaction must fail on its second instruction
and leave the starting unit available. These are predictions. A Crust
execution receipt and its own reproducible run are still required.

### Reproduce on the Crust side

1. Take the input bundle and ELF from one pinned run. Record its commit,
   input digest and ELF digest. Use only the disposable public test accounts
   in a fresh local VM. Never fund them or submit these bytes to a network.
2. For **each** case create a fresh LiteSVM with the defaults in
   [solders 0.29.0](../../tools/security/litesvm.lock). Load `vault.so`
   under `program_id`. Restore `initial_accounts` in the order authority
   (fee payer), delegate, vault, mint. Addresses and owners are base58,
   data is standard padded base64, executable is boolean, and lamports
   and rent epoch are unsigned decimal strings. The program and VM
   built-ins come from the ELF and the pinned environment.
3. Decode `signed_tx_b64` as a legacy transaction. Check its SHA-256
   over the decoded bytes, its signatures and the fresh bank blockhash.
   Use `instruction_cases` to index the 32 zero-based peer inputs.
   Independently encode those instructions with Crust. Compare payloads,
   program ID, ordered accounts and privileges with the signed message,
   substituting the four public role keys above for the ABI fixture keys.
   Submit the **original signed bytes** to the local VM. Do not replace
   the blockhash or sign again. Stop on unexpected inputs.
4. Record what the bank committed, including the payer fee for failures.
   Cases 0–31 replay single debits. Cases 32–34 cover authorization,
   insufficient funds and a two-debit transaction where the second fails.
   The last case must preserve the original vault bytes after rollback.
   The combination of ordinal and initial state matters because multiple
   cases can use the same signed bytes.
5. Emit `runtime-crust.json` from the independent observations. Publish
   the pinned Crust runner revision, environment, run link and JSON digest
   separately. Compare only after recording the independent result.

### Receipt format and comparison

Use the same JSON shape as `runtime-rootbit.json`. The top-level keys
are `schema` (`rootbit-crust-runtime-v1`), `producer` (`crust`),
`revision` (full lowercase Crust commit SHA), `inputs_sha256`,
`elf_sha256` and `cases`. All SHA-256 digests use lowercase hex.

Each row has exactly these fields, in any object-key order.

| Field | Value |
| --- | --- |
| `id`, `transaction_sha256` | Zero-based case number in order and SHA-256 of the raw signed bytes. |
| `error`, `failed_instruction` | The exact custom error number and first failing zero-based instruction. Both are JSON null for success. Any other error kind fails this pilot. |
| `fee`, `inner_calls` | Integer fee in lamports and count of all inner instructions. |
| `rolled_back_prior_instruction` | Boolean true only for the failed second debit, checked against the full account snapshots. |
| `final_accounts` | The four observed post-transaction accounts in the same order and shape as `initial_accounts`, including unchanged accounts. |

The [offline comparator](pilot.py) uses Python's standard library. In a
GitHub Actions job, use a trusted Rootbit artifact directory and only
the peer JSON. Pin both the runner revision and digest of the raw file
from the independently reviewed Crust run.

```sh
python -B -m interop.crust.pilot "$RUNNER_TEMP/crust" runtime-crust.json \
  --peer-revision "$CRUST_SHA" --peer-sha256 "$CRUST_RECEIPT_SHA256"
```

The Rootbit workflow first replays each exported transaction without
re-signing. Fourteen negative controls check that altered receipts fail.
A comparison can establish agreement on these rows. It cannot establish
who produced a JSON file or whether an independent implementation ran.
Review the separate run and provenance before reporting interoperability.
CU and logs stay outside this equality check.
