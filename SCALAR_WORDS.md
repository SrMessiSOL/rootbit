# Experimental scalar word lowering

Enable with bundle(routes, scalar_words=True). The default stays byte stable.
This is an opt-in compiler experiment. Do not promote based on one workload.

The scalar path encodes signed 64-bit values as x + 2**63 by flipping the
high bit at the ABI boundary. Order is unsigned in that representation.
Checked sums and differences choose a checked unsigned operation based on
the second operand. For u64(x-y), the biases cancel. Underflow rejects
negative results and the upper bound rejects signed overflow, in that order.
Unsupported signed expressions retain the ordinary representation.
The register pass forgets constants across labels, calls and protected writes.

Run python -m unittest discover -s tests -p test_scalar_words.py with solders.
The test pairs 486 boundary cases against the default compiler and a Python
integer oracle. Review the representation boundary, custom error order, and
liveness independently before enabling this policy more broadly.

An external six-route workload yielded 31,688 to 19,880 bytes locally.
Predicate compaction alone reached 29,784 bytes. We discarded changes to
outlining thresholds and spill folding. No verifier or call budget change.
These observations do not establish a universal size or compute benefit.
