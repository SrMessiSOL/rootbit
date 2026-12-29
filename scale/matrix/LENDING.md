# Multi-account reserve conversion histories

## Contract before compilation

[Row 45](ADVANCED.md) exercises the conversion in isolation. A complementary
test will require agreement on a shared reserve, two independently signed
position books, transaction boundaries and all preserved bytes. This is a
local ledger model. Existing Rootbit account checks, checked wide arithmetic,
mutable record views and direct field assignments suffice. The compiler
does not need a reserve instruction.

Each book names the reserve and its signer, followed by packed 24-byte
records of cash, collateral and an opaque eight-byte marker. A call supplies
one book and one reserve, with a separate fee payer. Check the expected
revision, bindings, operation, amount and conversion rate before selecting
one complete record. A mismatched signer, zero amount, invalid index or
partial record must leave the ledger unchanged. Only the selected cash and
collateral and the reserve's available liquidity, supply and revision can
change. The reserve's borrowed WAD amount and opaque bytes are immutable.
Check that total cash plus available liquidity stays constant and the sum
of collateral across both books equals supply after each committed call.

Use the row 45 exchange rule. For nonempty supply the rate is the floor of
supply times 10^18 divided by total liquidity including fractional debt,
in units of 10^-18. Empty reserves bootstrap at parity. Reject an inconsistent
empty reserve, a zero rate or a conversion rounded down to zero. Deposit
debits cash, credits collateral at the rate rounded down, adds cash to the
reserve and increases supply. Redemption performs the reverse conversion
with the inverse rate rounded down and requires sufficient available cash.
The last share must not disappear while fractional debt remains. Otherwise
the next depositor could face an inconsistent zero-supply reserve. After
the available-cash check, full redemption with zero debt already implies
zero remaining cash. Rounding the rate down can only raise the inverse
quote, so a full redemption pays at least the initial integer liquidity.
The liquidity check bounds it above by the same amount.
Check the minimum received and revision increment last, so errors after
tentative writes also exercise rollback. Rejection restores the entire
transaction while preserving earlier commits. Charge fees independently.

## Evidence required

Run `python -B -m scale.matrix.lending --out ../report` with the pinned
dependencies. Replay the same signed inputs across builds and compare
all account bytes and metadata, error code and instruction index, fees,
return data, program logs and inner calls. Verify the recognized dynamic
member writes on each linked image. The local write proofs do not establish
correctness of the exchange formula or all writes to the fixed reserve.
Compare those against a separate rational model with full-record frames.

Vary the capacity of books supplied to the program from 2 to 32 to 1,000
records without changing the transaction or the ELF. Separately vary the
number of conversions in one signed transaction. Report accepted and
rejected costs apart. These are model histories outside the 50-row totals.
There is no asset custody, interest accrual, token CPI or upstream ABI
equivalence. Provisioning and initial balances are trusted fixtures.

## Local scalar read rule

Binding the two original balances once reduced six dynamic reads to two.
The allocator can then hold the first offset in another register, and
the original verifier required r2 even when the comparison and address
addition both used r9. Accept a renamed offset only in allocated code.
The register must be a scalar candidate distinct from the account base,
length r3, address r4 and frame pointer. The unsigned upper-bound check
must be followed immediately by addition of the same register to r4,
then the width-matched load. Keep the contiguous single-entry interval,
both rejection edges and exact rebuild. Reject changes of register,
intervening stores, branches or clobbers. Bounds apply to any offset
value reaching the comparison. This local rule cannot prove that an
earlier computation selected the intended record.

The [station control](../../tests/test_allocated_reads.py) uses the same
rule on a read-only weather record. Besides the two working programs, it
checks mismatched operands, scratch and frame register conflicts, a changed
instruction in place of the addition, a branch entering after the guard
and an unexpected register in a build without allocation.

## Signed results

The 22 histories have 19 accepted and 29 rejected transactions per profile,
including four rejections after one or more earlier instructions in the
same transaction. Results include the repeated scaling probes. A final
share with one unit of cash and 10^-18 units of debt would quote one unit
of cash. Redemption now rejects before the minimum-output check, leaving
the reserve and the original claim intact.

The control uses typed ranges, compact arithmetic and decode-first dispatch.
Allocated enables register allocation. Combined adds compact scanning,
compact predicates, signed words, literal reuse and word proofs. No measured
transaction became slower than its control.

| Profile | ELF bytes | Accepted CU | Rejected CU |
| --- | ---: | ---: | ---: |
| Control | 20,408 | 2,247,604 | 2,217,777 |
| Allocated | 19,200 | 2,107,700 | 2,079,849 |
| Combined | 16,808 | 2,010,909 | 1,984,297 |

Separate builds with `packed_loads` and `prefix_loops`, individually and
together, produced the identical combined ELF. This program selects a
record directly and reads two whole words. Neither new transformation
matches that shape.

Holding the signed input constant, growing a supplied book from 112 to
832 to 24,064 bytes did not change CU on the four shared probes. That says
nothing about the cost of storing the book. At fixed capacity of 1,000,
the combined image processed successive one-unit deposits as follows.

| Instructions | Signed bytes | Success CU | Reject final minimum CU |
| ---: | ---: | ---: | ---: |
| 1 | 366 | 22,825 | 22,821 |
| 4 | 486 | 171,289 | 171,285 |
| 22 | 1,206 | 1,062,073 | 1,062,069 |

The next signed transaction measures 1,246 bytes offline, crossing the
1,232-byte budget used here. The 22-instruction result does not predict
a maximum for other message formats or bank limits. The first deposit
bootstraps the reserve. Later deposits also compute a wide exchange
rate. These measurements still leave the cost of that arithmetic open.
