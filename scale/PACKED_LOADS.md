# Single loads for a checked account field

## Expected behavior

A checked `u16` or `u32` account field must return its little-endian
unsigned value, including at an odd byte offset and at the end of a
validated prefix. Preserve every prior account check and application
error. A read after a store must see the updated bytes. Failure after a
store must roll the transaction back.

The existing scalar lowering reconstructs these values from individual
bytes, multiplying each by its weight and adding the products. Header
guards already handle a narrow subset of leading checks, moving them
into dispatch. This experiment preserves the original point of each read
and can therefore cover later roles, ordinary calculations and loops.

## Proposed rule

Under `typed_ranges=True, packed_loads=True` on checked programs, allow a
single halfword or word load only when a local initializer is exactly
a sum of two or four byte fields multiplied by successive powers of
256, in ascending adjacent offsets within one validated account.
Each partial product and sum lies in [0, 2^32 - 1], so none of the
removed arithmetic can fail. The hardware read must touch exactly those
bytes. No load may cross a branch, call, write, or account validation.
Fall back for ambiguous bindings, layouts, gaps, other widths, dynamic
offsets or noncanonical arithmetic. This is a local lowering rule,
independent of source names and application-specific error numbers.

Test fixed and prefix account layouts in unrelated programs. Compare
the prior lowering with signed LiteSVM execution, full bytes, error order,
rollback, executable size and CU. Keep ordinary mode unchanged.

## Evidence

Run `python -B -m unittest discover -s tests -p test_packed_loads.py -v`
with solders 0.29.0. The standalone builds here use typed ranges and
register allocation. Only the candidate has packed loads enabled.

| Program and path | ELF bytes before / after | CU before / after |
| --- | ---: | ---: |
| Grade, u32 success | 1,328 / 640 | 130 / 44 |
| Grade, invalid field | 1,328 / 640 | 81 / 39 |
| Grade, earlier error | 1,328 / 640 | 36 / 36 |
| Fares, odd-offset u16 read, write, read | 1,296 / 856 | 127 / 72 |
| Fares, late error 692 with rollback | 1,296 / 856 | 102 / 66 |

The same cases run through a two-handler link. Tests include a short
prefix, nonzero trailing bytes, the high bit, overflow, and rejected
alternate expressions. The compiler relies on the existing checked
account layout and little-endian sBPF memory semantics. A local
arithmetic argument and these tests do not prove the whole binary.

The group case in `test_prefix_loops.py` combines this policy with
[inactive suffixes](PREFIX_LOOPS.md). Its two-account search retains
the linked group validation and dynamic read checks. A malformed second
member still rolls back the ledger update made on the first.

| Policy | ELF bytes | Success CU | Late size error CU | Missing target CU |
| --- | ---: | ---: | ---: | ---: |
| Control | 1,720 | 655 | 307 | 682 |
| Prefix only | 1,720 | 617 | 273 | 648 |
| Packed only | 1,568 | 484 | 269 | 492 |
| Both | 1,568 | 446 | 235 | 458 |
