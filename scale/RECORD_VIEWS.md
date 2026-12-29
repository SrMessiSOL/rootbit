# Packed account records in the v4 experiment

## Expected behavior

Select one record by a checked unsigned index, evaluate the index once, then read or update named fields. Invalid indices must fail even when no field is read. A successful update may change only bytes belonging to the chosen field. A failed update must preserve all account bytes. Offsets are relative to the declared account layout, including any leading header. A fixed opaque field retains its declared extent. A [runtime tail](DYNAMIC_TAIL.md) spans the bytes after the declared minimum of a prefix or grow account.

## Example

```text
program journal
checked integers
record Entry sequence:u32 value:u128 observed:u64 flags:u16 status:u8
input idx:u64
account data mut owned prefix header:u64 records:opaque62 footer:u64
view mut item = data.records[idx] as Entry
    item.value = item.value + 1
    let changed:u128 = item.value
endview
require changed > 0
accept
```

The record takes 31 bytes with little-endian fields in declaration order. There is no implicit padding. The account declares two entries. The member named value starts at byte 12 for the first record and byte 43 for the second. The index must be less than two. Header, footer, sibling item and trailing data stay intact. A numeric read returns its declared width. Conversions have to be explicit.

For a variable number of entries, declare only the fixed header and use
`view mut item = tail(data)[idx] as Entry`. The runtime checks that every
record is complete and that the index is in bounds before multiplying by
the record width. For a grow account the tail begins at the declared
minimum after entry growth. A field explicitly named `tail` remains a
regular field.

## Scope and permissions

- A plain view is shared. A mutable view requires both mut and owned on its account.
- A mutable view excludes every other loan on the same region, even if two index expressions appear disjoint. Separately declared regions can be borrowed together. Raw reads from the same account are disallowed during an exclusive loan. Raw writes, CPI and resizing are forbidden while any loan is live. Existing checked account validation still controls runtime account aliases.
- Endview releases the loan. A value copied into a scalar local keeps its enclosing scope. A loan cannot cross a branch boundary or escape a loop.
- Each viewed region must hold an integral number of records, each at least eight bytes long. Packed fields support u8, u16, u32, u64, u128 and [i128](SIGNED_RECORDS.md) numeric access. Signed i128 members preserve their little-endian two's-complement representation and use checked signed arithmetic. Other known widths may contribute to the layout without numeric access. `is_zero(item)` and `is_zero(item.status)` accept a single record or field of at most 256 bytes. The inclusive notation `is_zero(item.flags..status)` checks adjacent bytes from the start of flags to the end of status.
- Reads of u8, u16 and u32 use their exact width. The standalone load8, load16 and load32 operations return a zero-extended u64. The optional [byte store](BYTE_STORES.md) writes a fixed u8 directly. By default, read-modify-write operations on u8, u16 and u32 select an eight-byte window entirely within the record. Near the end of the final record the window moves left. A wider load starting directly at the field could otherwise read the next record or pass the account boundary.

## External account fixture

The optional `views_records.inc` and `views.inc` fragments exercise 196-byte domain records and 144-byte leg records, including nested read-only loans during duplicate checks. A leg's signed basis is represented as two limbs. Its inactive state must contain a nonzero scale constant, so two field ranges on either side are checked separately. An isolated build with the existing 687 cases agreed on errors, bytes and CPI. This isolates the effect of the view migration. Use the complete current bundle for the final cost comparison.

## Evidence and limits

Run `python -m unittest discover -s tests -p test_record_views.py` with solders available. The test set covers declarations and scope errors, a 31-byte journal with unaligned fields, an eight-byte record with seeded narrow writes, disjoint loans and the 196-byte external record shape at indices 0, 15, 31 and 32. The 196-byte fixture tests access and rollback only. No protocol code or constants enter the lowering rules.

The [runtime tail tests](../tests/test_dynamic_tail.py) check different account lengths with one parcel depot program. The [signed reading tests](../tests/test_signed_record_views.py) compare full sensor log bytes, report fields and rollback for fixed and runtime regions.

The current implementation normalizes source to checked scalar operations before typed analysis. This reuses checked loads and bounded writes. It expands line numbers and loses explicit loan information downstream. Unsupported entry bodies fail instead of silently switching to mixed lowering. Body-level tests are essential because the expanded operations alone cannot recover the original borrowing intent. A future typed view node would preserve source spans, record relationships and opportunities to reuse bounds checks. Other signed widths, pointers stored in accounts, nested records and method receivers remain open.
