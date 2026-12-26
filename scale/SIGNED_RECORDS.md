# Signed 128-bit members in packed records

## Contract before implementation

A signed member in an existing fixed byte region or an account suffix
must read and write the same 16 little-endian two's-complement bytes as a
direct checked i128 account field. Every bit pattern is valid, including
the minimum signed integer. The record may be unaligned. Evaluate the
index and each assigned expression once. Preserve unrelated fields and
other records. A failed adjustment must restore the full original account.

~~~text
record Reading device:u16 drift:i128 flags:u8
account log mut owned prefix revision:u64
view mut point = tail(log)[index] as Reading
    point.drift = point.drift + correction
endview
~~~

Use the same field syntax for a fixed region such as `log.samples[index]`.
Apply the existing checked conversion, arithmetic, bounds, ownership,
mutability and exclusive access rules. Unsigned-to-signed numeric conversion
still rejects values above the signed maximum. Signed-to-unsigned numeric
conversion still rejects negatives.

## Baseline and decision

The layout reader already reserves 16 bytes for i128. Access via either
kind of view fails with `expected unsigned member`. Simply casting the
unsigned load would reject negative data. Negating the minimum to emit its
magnitude would overflow. Reuse the checked scalar compiler's existing
two-limb unpacking and two's-complement storage path in the view expansion.
Keep the conversion between bytes and signed values internal. No new
wire tag, opcode, public conversion function or source annotation is needed.

## Implementation and evidence

The view expander marks the packed read or write for internal conversion.
The checked frontend validates the operand type, then the scalar lowering
uses the same sign decoding and conditional two's complement as direct
account fields. A write snapshots the signed result before emitting the
two existing bounded stores. These private expressions disappear before
physical IR encoding. Fixed records retain the checked flag. Writable tails
also retain the existing tail-store capability.

Run `python -B -m unittest discover -s tests -p test_signed_record_views.py -v`
with solders installed. The sensor calibration program uses a 9-byte header
and 19-byte readings with unaligned signed values. In a local run 67
transactions committed and 20 rejected with exact rollback. The tests
cover both signed extremes, low-limb carry and borrow, zero, sign changes,
minimum minus minimum, shared reads, direct writes and late failure after
updating a separate report. The main matrix uses both optimization modes.
Other signed widths and formal proof support remain outside this experiment.
