# Ordered groups of program records

A portfolio can depend on several markets. A warehouse must check the
entire shipment before promising any stock. Both need a bounded number of
writable, program-owned records of one packed type. Zero is legal. Visit
the records in transaction order. Preserve the first failure and rollback
of the entire transaction, including writes on earlier iterations. Reject
a duplicate, wrong program, wrong length or missing write privilege before
using that record. A successful complete traversal establishes those
metadata checks for a subsequent traversal. Read the current data again.

~~~text
account lots remaining group 8 lot owned units:u64 price:u64
for i in 0..len(lots)
    total = total + lot.units
done
for j in 0..len(lots)
    lot.units = 0
done
~~~

Existing groups provide account roles for fixed CPI patterns. A lookup
gives a read-only record selected by key. Neither operation permits the
ordered update above. Keep the packed layout explicit and checkable. Limit
this extension to one owned role and complete top-level passes without
early breaks, CPI or account lifecycle operations. Only ordinary field
writes may update group members. No pointer may escape an iteration.

## Replay

Run `python -B -m scale.collections.shipment` for the signed multi-account
workload. The program checks the order, quantities and totals of up to
eight lots before updating stock. A later rejection must undo every
earlier update. The report compares the usual per-pass guards with
metadata reuse, including repeated transactions using the previous state.
The optimized build still loads current field values. Saving the length
as a number and looping over that number does not start a record traversal.

Across 23 signed transactions, five committed and 18 rolled back in both
builds. Seven used fewer CU and 16 tied. The ELF fell from 3,072 to
2,920 bytes and total compute from 10,444 to 9,969 CU. The eight-lot
case fell from 1,538 to 1,386 CU. A late frozen lot rejected at 578
instead of 635 CU. These are local LiteSVM measurements.

The linked checker matches the serialized record stride, counter,
protected slots and first-pass metadata checks. A later pass can skip
those checks only when entry follows complete validation of the same
list. The zero-count path skips both bodies. This proof covers traversal
and recognized reads. The shipment model checks the resulting account
contents separately.
