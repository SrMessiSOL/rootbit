# Three-account BurnChecked comparison

## Contract

Exercise the account and arithmetic rules behind workload 22 using the
classic 165-byte token account, 82-byte mint and a single authority.
The mint and source are writable, the authority is independent and the
fee payer is a fourth key. For each accepted burn, reduce both the source
balance and mint supply by exactly the amount. Only a delegate acting on
its own allowance may reduce it. Exhaustion clears the option tag and
retains the inactive key bytes. Preserve all other bytes and lamports.

Reject uninitialized state before the frozen flag, frozen accounts before
the native flag, then check funds, mint, precision, authority, signature
and allowance. Require the first failing instruction and exact error as
well as full transaction rollback, even after earlier successful burns.
Never translate observed VM errors to make a comparison pass.

Multi-account fixtures start with consistent supply. Keep the deliberate
inconsistent-supply case from the single-account model as a local guard
check. It cannot be counted as an equivalent ledger history. This probe
keeps the original matrix fixtures and denominator unchanged.

## Reproduction

Run `python -B -m scale.matrix.token_burn --out ../report` with the matrix
dependencies. The offline harness uses classic SPL Token from the pinned
LiteSVM installation. It checks the executable digest on each reference
bank. Each Rootbit build has the same wire instruction, account order,
seeded test wallets, token account and mint bytes. The program ID and the
owner of the two data accounts necessarily differ between implementations.
The report records their separate signed transaction hashes. Fees, full
account data, owner, lamports, first error and failing instruction index
must match their expected values. No inner instruction is expected. Logs
and return data are outside this comparison.

The classifier uses the real SPL errors from the start. The explicit
Rootbit error policy for each guard is part of the link recipe. The
verifier checks the linked control flow and a fresh build from the same
source. There are no dynamic records here. The VM and the independent
whole-transaction state model check the fixed account writes.

## Baseline and limits

At the first replay, twelve successes and eighteen rejections matched,
including four late rollbacks. The compact scan saves six CU per executed
instruction for three distinct records. The combined profile reduces
4,056 bytes to 3,008 and improves all 30 transactions over the Rootbit
control. SPL still uses fewer CU on every successful burn. Across
successes the sums are 1,991 for SPL and 4,338 for combined Rootbit.
Rejections total 4,853 and 5,270 CU respectively. The guard against
future regressions compares each combined cost and its ELF size with the
Rootbit control. The output reports slower cases against SPL separately.

The fixture includes preloaded grants, initialized and frozen layouts,
and individual native or uninitialized flag checks. It does not implement
creation, approval, freezing, unwrapping, Token-2022, multisig, aliases,
special system or incinerator authorities, malformed layout decoding or
a full token program. All runs use local banks and ample compute. No
deployment, real wallet or public cluster is involved.
