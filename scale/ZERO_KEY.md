# Clearing one stored public key

A lease registry revokes a previous delegate. A dispatch desk closes a
completed assignment. Both need exactly 32 zero bytes in one stored
public key while preserving the issuer, unrelated keys and surrounding
fields. A rejection before the write must take precedence. A later
rejection must reverse it together with any other state changes.

Use `lease.delegate = zero_key()` in a checked program. The destination
must be a writable program-owned data field under the existing field
assignment rules. The expression has no arguments, no account reads
and no dependency on a second zero-filled key. There is no conversion
from a number and no implicit zeroing of an entire record. Reject it
as a scalar value, a metadata write or a call with arguments. This
initial scope excludes indexed destinations and general key expressions.

Ordinary key copies require a source. A tail clear can clear unrelated
bytes and cannot reach a fixed field. An external account carrying a zero
key would add a transaction dependency. Use the destination's known
offset and width to store four zero words after validation. Keep the
same typed binary store form as other field assignments. No independent
whole-program proof follows from this local type and layout check.

Run `python -B -m unittest discover -s tests -p test_zero_key.py -v`.
The [cases](../tests/test_zero_key.py) cover an unaligned lease key, an
already cleared field, early and late errors, a short prefix, a normal
key assignment after clearing and malformed targets. The lease program
uses 792 bytes and 60 CU without optimization, 768 bytes and 58 CU with
optimization. The desk uses 824 bytes and 56 CU versus 816 and 55 on
the close path. These figures compare two builds with the new operation.
