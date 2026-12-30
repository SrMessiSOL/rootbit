# Checked floor division in word blocks

For `mul_div_floor(x, y, d[, extra])` keep the source, input order, ABI and
integer semantics unchanged. Evaluate all operands as before. With P = x*y
and D = d+extra in mathematical integers (absent extra is zero), return
floor(P/D) exactly if D > 0 and P < D*2^128. Otherwise fail with 11 at this
instruction. Earlier failures must still win. Later failures must roll
back every write, with transaction fees and call order unchanged.

The current opt-in prefix loop in #109 can bypass 32 zero bits at a time
but still shifts the entire product one bit at a time for every remaining
bit. The experiment replaces only the general, variable-factor division.
Check for a native word result using actual operand bounds, keep the
overflow guard on the general path, and use two corrected radix-2^32
estimates per 64-bit quotient block. Skip a whole block only when its
quotient is provably zero. No handler names, instruction tags or benchmark
constants may affect selection. Preserve the existing constant-scale path
and the default compiler profile.

Acceptance requires exact agreement with independent integer and ledger
oracles on actual ELF executions. Keep programs outside this lowering
byte-identical, compare every receipt and CU count separately, and report
size, execution costs and direct frame traffic separately. No change of
defaults, release or deployment is part of this experiment.
