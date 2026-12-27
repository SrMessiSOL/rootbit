# Instruction envelopes and fixed account roles

## Contract set before testing

Experimental C07/C08 evidence. A repair shop records finished jobs after a
technician signs. A second instruction sets capacity on a supervisor-signed
account. Selectors, lengths and role counts differ. Finishing too many jobs
must fail after the tentative write and leave the account unchanged.

* Preserve the old defaults. Reject missing or surplus accounts and trailing
  bytes unless the author explicitly changes the applicable rule.
* With decode_first, reject unknown selectors, malformed lengths and empty
  instructions before evaluating role count, alias, signer and write access.
  Check arity before permissions, then run the requested handler. Map each
  failure to the configured error, including a one-account handler.
* With allow_extra_accounts, accept an unused suffix of distinct or repeated
  accounts. Do not let that policy supply a missing declared role or relax
  alias checks in the declared prefix. Preserve the program ID and argument
  cursor when a suffix has odd-sized records and duplicates.
* With allow_trailing_input alone, accept an argument suffix but keep
  required account roles. Test both opt-ins together.
* Refuse ambiguous variants, duplicate selectors, non-boolean options and
  dynamic role lists in the new fixed-role decoder.

Check signed local transactions in LiteSVM against independent outcomes.
Check complete account images, payer fee, rollback and absence of CPI.

## Results

Run from the branch checkout with Python 3.13 and solders 0.29.

    python -B -m unittest discover -s tests -p test_dispatch_envelope.py -v

All six tests passed with no skips. Three compile-time checks cover options,
old binary stability and ambiguous selectors, including subselectors and
remaining-account layouts. The three runtime tests executed 135 transactions
in local LiteSVM instances.

| Runtime test | Success | Rejection | Total |
|---|---:|---:|---:|
| Default order and independent opt-ins | 7 | 10 | 17 |
| Instruction length, role count and permission priority | 0 | 84 | 84 |
| Declared aliases, duplicate roles, tails and rollback | 23 | 11 | 34 |
| Total | 30 | 105 | 135 |

The error table uses named instruction and arity errors for the runtime
tests. The C12 compiler lacks these options, so the byte stability test
uses only the older error mappings. A Git archive of ec7d576 and the
current compiler both produced a 2328-byte ELF with SHA256
2a8ad179851c3a7c8ca73cae7c5dbfd4938486cb904491abbb5d791703576dd9.

A duplicated account in a required position fails unless that position
declares the exact alias. A duplicate after the required positions is
accepted only in the permissive account mode. The dynamic instruction
scanner found the correct payload after distinct accounts with 3 and 19
bytes of data interleaved with short duplicate records. Combining trailing
data and extra accounts retained the requested effect and ownership
checks. The limit violation after a tentative store rolled back.

The tests use loader-created buffers. They exclude raw malformed loader
records, resource equivalence at arbitrary limits, CPI and formal proof.
The test configuration maps any arity mismatch to NotEnoughAccountKeys,
including extra accounts when exact arity is required. A program wanting
different errors for too few and too many accounts still needs a separate
policy. Keep both compatibility features explicitly selected.

## Same-selector account variants and call reach

Before integration, require a single wire size per selector in decode-first
mode. Decode the data before choosing an account layout. Under exact arity
choose the matching count. When trailing accounts are explicitly enabled,
choose the longest declared prefix that fits. Validate that handler exactly
once. A failed permission must never cause a retry with a shorter layout.
An additional signed shop receipt exercises the policy independently.

Validate each dispatcher target using the signed 16-bit branch displacement.
Keep the existing handler-local limit. Outlined functions and shared native
tails are reached by signed 32-bit relative calls and may be outside the
short branch range. Reject an out-of-range short branch at link time.

## Per-arity input prefixes

When every alternative for a selector explicitly opts into `trailing_inputs`,
require distinct exact account counts and `decode_first=True`. A nonempty
message selects the tag and exact arity first. Reject a missing or excess
account before testing that arity's minimum width. Empty input always fails
decoding. A short prefix for a valid arity fails before permissions. A longer
payload never changes which handler runs. Mixing exact and extensible
alternatives, duplicate arities and variable account counts remains invalid
for this policy. The repair shop shares a tag between its single-account
quota change and two-account completion in the signed tests.
