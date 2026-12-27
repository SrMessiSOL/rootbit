# Simple program contracts

These 20 small original programs target specific choices in the compiler.
Each consumes a packed little-endian instruction and one signed, writable,
program-owned account. The oracle checks every byte, including neighbors
of narrow fields. On failure the first custom error must match and all
account data must roll back. No program invokes a second program. Slots,
timestamps and identifiers are local data supplied in each case.

| ID | Contract | Required boundary behavior |
|---:|---|---|
| 1 | Counter | Accept an exact u64 maximum, reject a one-unit overflow. |
| 2 | Pause switch | Admit only the two flag values, including idempotent updates. |
| 3 | High score | Replace a u32 score only on strict improvement. |
| 4 | Registration | Require an empty identifier before checking the new identifier. |
| 5 | Compare and swap | Require the expected word, allow any replacement including zero. |
| 6 | Palette | Narrow a color index to a byte between two untouched fields. |
| 7 | Clock | Store a valid time as minutes since midnight. Check hours first. |
| 8 | Countdown | Spend positive turns, allowing an exact empty result. |
| 9 | Distance | Take the absolute distance from an unsigned anchor and reject zero. |
| 10 | Duration | Scale a positive bounded second count to milliseconds. |
| 11 | Grouping | Record quotient and leftover people, rejecting a group size of zero. |
| 12 | Clamp | Clip the input to a closed interval after rejecting reversed endpoints. |
| 13 | Thermometer | Apply a signed adjustment and reject i16 overflow in either direction. |
| 14 | Page extent | Bound the page number, then save the first and last byte inclusive. |
| 15 | Range quote | Use one checked sum to test a cap and to record remaining capacity. |
| 16 | Tile costs | Charge a rectangular grid per tile and store both cost and tile count. |
| 17 | Sequence | Require the next revision before replacing a value. Reject a wrap. |
| 18 | Retry log | Tentatively record an attempt, then check the divisor and ratio. |
| 19 | Seat claim | Change one free byte in a fixed array, preserving all other seats. |
| 20 | Code entry | Compare four digits in order and revert earlier progress on mismatch. |

The sources use existing checked arithmetic, ordinary guards, local bindings,
branches and fixed arrays. Two independent calculations may share a proven
expression on an immutable input, as in page addresses and tile counts.
The range quote also repeats a sum whose first evaluation can fail.
Preserve that failure ahead of the cap error. The retry log and code entry
exercise rollback after writes. Exact examples in [simple.py](simple.py)
provide a separate executable specification with explicit boundary cases.
The order groups language features and does not predict ELF size or CU.
