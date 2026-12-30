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

## Review and replay

In the new policy, the native path requires zero high halves and, for
x > 0, y <= MAX_U64 / x. A second denominator term must fit alongside d.
The zero check precedes division. Otherwise the full multiplication uses
32-bit digits. A product, old digit and carry sum to at most 2^64 - 1.
The high-half comparison includes the carry from the two-term denominator.
At physical loop depths six and seven, preserve the old division to avoid
exceeding the frontend limit of eight levels after inlining.

Write B = 2^32. Normalization scales both P and D by the same power of two.
P < D·B^4 guarantees space. For each digit the partial dividend T satisfies
0 <= T < B·D. With leading divisor digit v >= B/2 and place value L,
v·L <= D < (v+1)·L. Hence 0 <= T/(v·L) - T/D < B/v <= 2. Flooring both
terms and capping the first at B-1 yields an overestimate of at most two.
Subtract in place, bias the high digit by B and add D back once per borrow.
The corrected remainder lies in [0,D), restoring the next digit's premise.
Only strict leading-digit inequality can skip a high block. Equal leading
digits use both blocks. This arithmetic argument assumes faithful lowering
and execution. The signed VM replays are finite evidence.

Use GitHub Actions, workflow `quotient-prefix.yml`, on the reviewed
experiment head. Both `test_word_quotients` and `scale.matrix.word_small`
take `--out FILE`. The reserve job runs `reserve_peer.py` at the pinned
reference followed by `scale.matrix.quotient_prefix` and
`scale.matrix.word_ledger` at the candidate. Each job publishes per-case
evidence and hashes. Frame counts cover direct r10-relative accesses across
the whole image. The probes must reconcile with the original CU counts.
Only the reserve peer rebuilds Rust. The small-program check pins Rootbit
images and replays signed receipts. It makes no fresh cross-language claim.

The first attempt at f997207 passed the arithmetic oracle but cost 11 or
12 extra CU on 147 rejected transactions. It also used three additional
loop levels unconditionally. The revision reuses each saved partial sum
for its carry, materializes digits at first write, omits unused difference
temporaries and guards physical loop depth. Track binary growth separately
from any execution savings.
