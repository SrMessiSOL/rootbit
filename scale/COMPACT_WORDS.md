# Compact unsigned power-of-two arithmetic

## Observable contract

Keep existing Rootbit expressions such as `let whole:u64 = amount / 4294967296`
and `let part:u64 = amount % 4294967296`. The exact quotient and remainder,
checked multiplication, guard order, first error, index, state, fees, calls
and rollback must stay unchanged. A zero or unknown divisor still needs its
checks. The opt-in experiment must reduce the wide arithmetic images without
increasing the CU of any measured transaction. No release or default changes.

## Why this applies

The signed #110 reserve ELF has 161 double-slot literal loads. Its multiplication,
normalization, subtraction and quotient assembly repeatedly load the radix.
The existing late literal pass already shares some of these loads. Eliminate
a remaining load only if every use of that register up to its death is an
eligible unsigned operation on a single path. Keep all checked guards. No
rule depends on a handler name, input fixture, application or output size.

With 64-bit unsigned x and 0 < k < 64, division by 2^k is a logical right
shift, and the product modulo 2^64 is a left shift. Existing overflow
branches keep their original position and operands. Remainder by 2^32
is the zero-extended low word. At k = 31 the mask fits a positive signed
immediate. Other wide remainders retain the original code. These identities
apply at each instruction, not to the evaluation of its operands.

Require a complete two-slot literal, no interior branch entry or protected
write, distinct registers, canonical encodings and proven register death
on all following edges. Decline unsupported lifetimes and proof regions.
Update labels, source sections and loop latches together after selection.
All generated scalar operations must remain supported by the execution
and symbolic checkers. VM coverage is finite and separate from the arithmetic
argument.

The first Actions run at 03f4bc9 removed 57 of 161 double-slot loads from
the reserve image. It conservatively treated even source-line markers as
possible entry points. The resulting ELF still loaded a radix for a
remainder and a division on consecutive lines. The revision distinguishes
source-line markers from actual control-flow entries, retains special
sections and protected writes as barriers and relocates both source lines.
