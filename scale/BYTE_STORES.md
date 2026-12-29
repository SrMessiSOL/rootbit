# Direct byte writes to fixed records

## Expected behavior

A checked assignment to a u8 member changes exactly that member on a
successful exit. The selected record must exist before evaluating the
assignment. Preserve the same index, conversion and application errors
in the same order. An error in a later instruction must still roll back
the complete transaction except for its fee. Keep the syntax and the
default image unchanged.

~~~text
program weather
checked integers
record Report timestamp:u64 level:u64 state:u8
input tag:u8 slot:u64 mark:u8
account station mut owned code:u8 readings:opaque34
view mut selected = station.readings[slot] as Report
    selected.state = mark
endview
require mark != 0 else 82
accept
~~~

Two 17-byte rows follow the one-byte header. A successful assignment to
the second row changes byte 34 in account data. Index 2 must fail with
error 13 even if mark is zero. Mark zero with index 1 must fail with 82.

## Implementation and limits

Pass `typed_ranges=True, byte_stores=True` to `rb.dispatch.bundle` and the
same options with `records=True, fixed_regions=True` to `check_bundle`.
The experimental option is off by default. It does not change the source
grammar, ordinary builds, RPCs, deployment or the CLI profile.

The original [record view](RECORD_VIEWS.md) reads a word, merges the
member and writes the word back. With this option a fixed, mutable, owned
record captures the checked u8 value once, lowers a private store8 operation
and emits a one-byte sBPF store at the member offset. RB 7.1 marks the
internal instruction with BYTE_STORE. Raw store64, dynamic suffixes,
prefix and growing layouts and other member widths keep their old paths.

The logical slot check remains. The physical offset guard limits an
unsigned offset to the region size minus one. With [store_bounds](STORE_BOUNDS.md)
the existing fallthrough analysis can omit that guard only with a known
upper bound. For example, a validated index less than 4096 implies
17 * index + 16 is at most 69631, the last valid offset in 69632 bytes.
If the fact is lost, keep the guard. A byte write is a barrier to carrying
this proof to another store.

The independent checker decodes the linked store, verifies width, account,
displacement, field and record stride, and requires a one-byte frame.
For an omitted guard it works backwards from the address instruction,
checks the surviving index guard, excludes alternate entries and checks
each intermediate and the final extent with Z3. The earlier word theorem
still requires eight bytes. The proof assumes a valid loader, account
layout, stack and VM and sufficient compute. It does not certify the full
business expression, historical properties, transaction rollback or logs.
The signed VM tests separately check modeled effects and fees.

## Reproduce

~~~sh
python -B -m unittest discover -s tests -p 'test_byte*.py'
python -B -m tests.test_byte_stores_vm
~~~

Tests cover the start, middle and end of records, a distinct sensor
layout, a neighboring footer, repeated writes, a checked conversion
of 256 and transaction rollback. Controls include an intentionally
wrong value shared by both builds, the wrong member even under a
matching rebuild, incorrect guard thresholds, an invalid displacement
and the wrong store width. See the [Pinocchio comparison](matrix/record_bytes/README.md)
for identical signed inputs across two capacities and two rule versions.
