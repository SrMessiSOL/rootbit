# Fixed account bounds in native 128-bit arithmetic

A guarded cargo volume and an eight-bit distance suffice to calculate
`volume * distance + 1` without a two-word multiplication. A second
program captures a measurement, replaces its source and computes
`(saved + 7) / count` with signed 128-bit semantics.

## Observable promises

- **OnlyIf**. Keep explicit bounds, order of errors and the division
  precondition. A late failure undoes earlier writes.
- **Works**. With enough compute, every admissible case returns the same
  value as checked wide arithmetic. A valid result can exceed one word.
- **Effect**. Store both limbs. In the second program the numerator uses
  the captured measurement, even when the new measurement is larger.

## Decision and assumptions

The existing [wide native analysis](../rb/wide_facts.py) considered
immutable scalar ranges alone. With `field_ranges=True` and typed ranges
enabled, it can also consume fixed account bounds and immutable snapshots
at a call site. The compiler requires zero in each argument's upper limb
to justify a nonnegative word representation for either signed or unsigned
operands. Every intermediate operation must be total within a word.
Unknown sites prevent narrowing the shared body. Each site must independently
justify skipping the returned error check. All arguments still execute
in order.

The internal `__rbi_call` writes two mutable locals and has a pure numeric
body. This allows the caller to keep account facts through that operation.
A store to a potentially overlapping account field or an external call
still discards the relevant premises. No field fact enters a callee by
matching a name.

## Evidence

Run `python -B -m unittest discover -s tests -p test_wide_flow.py` with
the pinned VM installed. Compare unoptimized, checked scalar and field
range builds on identical signed inputs. The test checks exact receipts,
state, errors and rollback, retaining both orders of a shared call where
a second operand can exceed a word.

| Selected successful transaction | Control bytes | Enabled bytes | Control CU | Enabled CU |
| --- | ---: | ---: | ---: | ---: |
| Freight with volume 123 and distance 12 | 2,448 | 976 | 219 | 85 |
| Sensor with reading 98,765 replaced by u64 maximum and count 7 | 5,144 | 1,712 | 284 | 114 |

The control enables `typed_ranges`, `compact_math`, `register_alloc` and
`private_spills`. Both controls also reproduced byte for byte using the
prior `wide_facts.py` from 1ad011a with field ranges enabled. These are
two focused examples. Isolating this change on the 49 local workloads
preserved all 49 ELF hashes and all 278 transaction costs. A separate
trial on non-native product and ratio lowering yielded no gain on that
suite and was left out. This evidence does not cover all 128-bit inputs,
arbitrary calls or tight compute limits.
