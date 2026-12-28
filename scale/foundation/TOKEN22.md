# Token-2022 signed comparisons

[The runner](token22.py) tests five original programs from the pinned Foundation
tree. Its split mint handlers come from the Solana examples experiment at
`6342949a69848cf1e4341aea9af80aa9525704e4`. The harness builds every Rootbit
ELF from source. It binds each peer to a unique inventory path, framework,
topic, program ID, byte length and SHA-256. Each side executes a signed
transaction in a fresh LiteSVM bank.

## What each comparison establishes

| Original | Strict | Adapted successes | Adapted rejections | State differences |
| --- | ---: | ---: | ---: | ---: |
| Extensions, native | 0 | 10 | 15 | 0 |
| Extensions, Pinocchio | 0 | 14 | 21 | 0 |
| Extensions, Anchor | 0 | 12 | 18 | 0 |
| Basics, Anchor | 4 | 0 | 0 | 0 |
| CPI Guard, Anchor | 3 | 0 | 0 | 0 |

**OnlyIf.** The fixtures use distinct fee payer, authority and mint keys.
The fee payer signs independently. Creating the mint requires the mint's
signature and a paying authority. The authority also holds the other
specified mint roles. The caller supplies the allocation size, role keys
and five-token fee cap to Rootbit. These are trusted inputs in this
comparison. No equivalence for arbitrary inputs follows from it.

**Works.** Check the following seven mint workflows against Pinocchio.
Native lacks selectors for interest and permanent delegate. Anchor lacks
the combined close and non-transferable operation. The Anchor examples
use two decimals. Core examples exercise two and six decimals.

| Workflow | Expected mint effect |
| --- | --- |
| Default account state | Set frozen, then update to initialized |
| Interest bearing | Set rate 0, then 100, using the bank clock |
| Close authority | Set authority to payer |
| Combined | Add close authority and non-transferable in order |
| Non-transferable | Store the marker extension |
| Permanent delegate | Set delegate to payer |
| Transfer fee | Schedule 100 then 1,000 basis points, with the later rate at epoch + 2 |

**Effect.** Validate the complete modeled account objects, including
ownership, balances, base mint bytes, freeze authority, padding and every
extension byte. Check fee, first failure index and error independently.
After a complete setup, retrying creation in the same transaction must fail
and roll back all writes and rent debits. The fee stays paid. There are
18 such late rejections across the three originals.

### Adapted mint inputs

The [split profile](token22) allocates and invokes one Token-2022 operation
per instruction. The [chained profile](token22/chained) allocates, then
executes the fixed-size setup in one instruction. Both use a single atomic
transaction. The runner compares identical fees, state and errors, and
the same ordered CPIs with exact account keys, stack heights and payloads.
Instruction indices and signed bytes necessarily differ. Each original
case contributes one comparison across these two profiles.

The original programs use different instructions and account layouts.
For completed setup, verify each original CPI against the Rootbit trace.
The native and Pinocchio variants use InitializeMint with the Rent sysvar
where Rootbit uses InitializeMint2. Rejection codes and first failing
instructions can differ across these ABIs. The JSON records both.
A rejection count means both sides rejected and had the expected account
effects. It does not establish ABI or error equality.

**Prefunding is an explicit initialization policy.** The fresh-only handler
rejects an existing balance with error 13. That rule caused two state
differences with Anchor. Its close authority and permanent delegate use
an initialization constraint allowing a funded empty account. For these
two operations both Rootbit builds include [a second route](token22/12_prefunded.root).
The selection depends on the declared operation, never the observed balance.
The route checks both signatures and reads the bank rent. A zero balance
uses CreateAccount. For a shortfall, CreateAccountAllowPrefund receives the
mint, payer and exact difference. At or above rent only the mint is forwarded
and the debit is zero. Already allocated data must be rejected by System.

The paired trials exercise empty, one lamport short, exact and excess
balances, occupied data and a repeated allocation after successful setup.
Successful and late rollback trials check ordered CPI bytes and keys. These
observations require a bank with CreateAccountAllowPrefund enabled.
The additional route costs 2,952 bytes in each Anchor comparison bundle.

### Strict signed inputs

The [mint handler](token22/issue.root) uses the original Anchor
discriminator, argument and account order, and MintTo. It checks minting
42 or zero units, missing authority signature and incorrect authority.
The [guard handler](token22/guard.root) uses an existing recipient PDA and
an initialized source with CPI Guard. It transfers one unit when disabled,
rejects with token error 42 when enabled and checks an unsigned sender.
Both bind the actual sender signer check to Anchor AccountNotSigner
(3010) before CPI. Strict cases require matching signed transaction
hashes and lengths, modeled accounts, fees, first errors, indices and
complete CPI records. Logs and CU can differ.

The separate [transfer suite](TOKENS.md) covers Pinocchio CPI Guard.
No coverage is claimed here for recipient creation, other extension
operations, transfer hooks, collection of fees or complete programs.
The reports show ELF sizes and successful transaction CU, wire bytes
and fees separately. Larger bundles may include different instructions.

## Reproduction

After the [Foundation build](README.md), run the matching group from the
repository root. Use its own inventory, ELFs and output directory.

~~~sh
python -B -m scale.foundation.token22 --group core --inventory ../report/foundation.json --elf-dir ../elf --out ../report
python -B -m scale.foundation.token22 --group anchor --inventory ../anchor-report/foundation.json --elf-dir ../anchor-elf --out ../anchor-report
python -B -m unittest discover -s tests -p 'test_foundation_token22.py'
~~~

The CLI writes `foundation-token22.json` and `foundation-token22.md`.
[Local tests](../../tests/test_foundation_token22.py) exercise Rootbit and
the model. They cannot substitute for the inventory run.
