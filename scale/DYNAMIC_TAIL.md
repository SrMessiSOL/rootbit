# Checked runtime regions

## Expected behavior before implementation

A program needs one binary for multiple sizes of record storage. Preserve
the fixed header, account length, unrelated accounts and all untouched
records. For a declared prefix of M bytes and runtime data length L,
the region tail(account) is the half-open range [M,L). A grow account
uses the length after its existing entry growth. No allocation or further
resize occurs. A fixed opaque field never grows with the account.

~~~text
program depot
checked integers
record Parcel value:u64 status:u8
input slot:u64 value:u64
account depot_data mut owned prefix version:u8
view mut item = tail(depot_data)[slot] as Parcel
    item.value = value
    item.status = 1
endview
accept
~~~

Evaluate the unsigned index once. At view entry require the entire tail
length to be a multiple of the record width, then require the index to be
strictly less than the record count. Do this even for an unused literal
index. Multiply only after the checks. A raw store64(tail(account), off,
value) is byte-relative and does not imply a record layout. Reject it
unless the remaining region contains at least eight bytes and off is at
most its length minus eight. Check before forming an address. A failed
transaction must restore its original length and bytes.

Use the existing checked prefix and grow account layouts, fixed record
declarations, loans and bounded loops. Mutable access requires writable
program ownership. A second loan of the same suffix must obey the same
exclusivity rules as a fixed field. Fixed header fields and suffixes are
disjoint. Existing raw read and effect restrictions still apply during
loans. Require checked source for writable tails and reject unsupported
proof modes. No unsafe pointer or new allocation API is needed.

## Decision

At cf1d43a reads can already use data_len and checked load operations.
zero_tail can clear a complete suffix. Declared opaque regions support
indexed writes but their size is fixed. The original view expander and
store checker both reject runtime regions. A maximum-sized declaration
rejects valid shorter accounts and exposes physical displacement limits.
An implicitly reserved field name would collide with existing tail fields.
Use a contextual region expression and retain the fixed layout unchanged.

## Validation and limits

The [parcel depot](../tests/test_dynamic_tail.py) has a 13-byte header and
19-byte packed records. The same delivery program serves 1, 3 and 3,451
lockers, including writes past byte 65,535. The test compares all bytes
with an independent Python struct model. It changes the index during
the loan and checks a rejection after the write. Other cases cover a
short header, partial records, invalid indices, ownership, permissions,
a 128-bit field and a field named tail alongside the runtime region.
The suite ran 93 signed LiteSVM transactions across these variants.
25 committed and 68 rolled back. Delivery emitted 5,592 bytes with
optimization enabled and 6,832 without it.

Review found two raw 32-byte key predicates that could read borrowed
data directly. The same mutable-view rule now covers those reads in
both fixed fields and tails. Reading another account remains valid.
The [binary tests](../tests/test_tail_ir.py) check capability agreement,
old encodings and refusal to prove a program with runtime stores.
A separate market initializer applied the same operations to 1,797-byte
records with capacities 1 through 32, without compiler special cases.

Each declared header and record must still fit the packed layout limit.
A view requires at least eight bytes per record. The suffix may exceed
that layout limit. Its storage is provided by the account. Runtime
bounds do not guarantee a program fits a given compute budget.
Zeroing and raw stores operate on bytes and do not validate record
invariants. The [local frame checker](WRITE_FRAMES.md) checks each physical
suffix store or clear separately. Whole-program verification remains unsupported.

~~~sh
python -B -m unittest discover -s tests -p 'test_*tail*.py'
python -I -S tools/check_playground_imports.py
~~~
