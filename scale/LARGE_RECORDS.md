# Large fixed records

## Contract

An existing account with a known size can hold a table larger than a
signed 16-bit instruction displacement. A valid selected row must yield
its own fields, including the last byte of the final row. A write
must preserve the header and every other row. Reject a wrong extent,
invalid row or late application error with the original status and
transaction rollback.

Keep the existing notation. For example, a table of 4,096 pairs of
words occupies `account table owned entries:opaque65536`. A selected
read can use `load64(table, slot * 16 + 8)` after checking the slot.
The table size determines the admissible range. Only the constant
displacement of each physical load or store must fit in a signed
16-bit operand.

The initial implementation rejected a table with 2,043 such rows
because it compared the entire layout including 88 bytes of loader
metadata to 32,767. Raising that constant alone would allow a named
field at an unencodable displacement. Keep the original bound on all
fields that precede a final opaque region. Permit this larger extent
only on checked fixed data accounts, up to 10 MiB in total. Existing
prefix accounts can still assert a larger runtime length. Leave
arrays expanded to individual named fields, record type widths, group
members, lookup targets, growing headers and initialization unchanged.
This is an addressing limit. Transaction budgets and account provisioning
remain separate constraints.

## Addressing and proof scope

Under `record_bounds=True` the compiler separates the complete byte
range from the encoded displacement. A nonnegative affine expression
can use a counted loop, checked slot or immutable remainder. A fixed
extent comes from the ABI check. A short prefix can supply an exact
length through a dominating equality on `data_len`. All valid record
endpoints must fit in that extent. Without this evidence the read
keeps its dynamic guards.

For scalar reads, split the constant part into a multiple of 32,680
bytes and a remainder. Add the multiple to the pointer only if needed.
The 88-byte header plus the remainder fits even at the last byte.
The pointer can be reused only within the same window and under the
existing [selection rules](SELECTED_INDICES.md). Four-word key probes
still require their last word displacement to fit. Their fallback
performs the ordinary checked offset calculation.

`check_bundle(..., reads=True, record_bounds=True)` derives the
address again, checks the linked add, displacement and reuse, and
proves the full range including the first and last choices. The extra
pointer shift is nonnegative and bounded by the proved final offset.
The proof assumes the checked account base and size established by the
prologue. It does not establish the entire loader or ABI.

Use `fixed_regions=True` in `check_bundle` or `check_writes` to
inspect fixed opaque word stores on plain mutable owned accounts.
The checker follows the live or spilled pointer, verifies the status
13 branch and proves that exactly the in-field eight-byte windows
are accepted. It proves the payload and preservation of bytes outside
the selected window, assuming the evaluated offset and right-hand
side. The runtime store guard remains. Equality of a source record
selection and its eventual write offset through arbitrary expressions
is still open. The signed traffic program checks that relation against
the complete expected bytes, including rollback. Combining `records=True`
with `fixed_regions=True` in the linked checker also checks
[fixed member updates](FIXED_RECORD_FRAMES.md) in the supported templates.
The [suffix record proof](RECORD_FRAMES.md) remains available on its own.

## Capacity replay

Run `python -B -m unittest discover -s tests -p test_large_records.py -v`
with the pinned LiteSVM and Z3 packages. For the signed scaling rows use
`scale.collections.selection.measure((2042, 2043, 2048, 4096), (1, 8))`.
The control uses the same compiler with record bounds disabled. Both
profiles must accept the new declarations before the comparison.

| Program | Rows | Jobs | ELF bytes before / after | First call CU before / after |
|---|---:|---:|---:|---:|
| Courier | 2,042 | 1 | 1,656 / 1,480 | 175 / 155 |
| Courier | 4,096 | 1 | 1,656 / 1,480 | 175 / 155 |
| Courier | 4,096 | 8 | 1,656 / 1,480 | 917 / 757 |
| Calibration | 2,042 | 1 | 1,936 / 1,672 | 55,317 / 30,794 |
| Calibration | 4,096 | 1 | 1,936 / 1,672 | 110,775 / 61,604 |
| Calibration | 4,096 | 8 | 1,936 / 1,672 | 111,545 / 62,234 |

Across 96 signed pairs including consecutive calls, late rollback
and recovery, 92 cost fewer CU and four tied. At fixed job count,
direct lookup stays constant. Reconciliation visits every row and
costs 15 additional CU per row in the optimized image. The executable
sizes stay constant across these capacities. The 10 MiB boundary is
tested as a declaration only. These measurements use a local runtime
and do not estimate network fees or deployment costs.

The CI report from `python -B -m scale.collections.selection` also
includes four-job rows and the original 2–64 capacity grid. It covers
60 configurations and 360 signed pairs, with 350 improvements and
10 ties. The 96 large-table pairs above are a subset of those 360.
