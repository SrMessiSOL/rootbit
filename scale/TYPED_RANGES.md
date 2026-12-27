# Typed ranges and proof reuse

## Contract before implementation

A user writes ordinary checked arithmetic, for example
`require quantity <= 1000 else 7001`, followed by `quantity * 10`.
The first guard must still reject 1001, with the same error and rollback.
On its successful successor the multiplication cannot exceed 10,000.
Prove the arithmetic property along this path before removing a machine
guard. Preserve operand evaluation even when the enclosing operation is safe.
At an unknown bound, a zero divisor, an overflowing intermediate, a join
without a dominating fact or a possible change to a premise, retain the check.

The existing interval helpers mostly serve untyped fixed layouts.
Checked programs already lower narrow integer conversions to word-level
facts and guards. Derive ranges from the physical input width and from
successful comparisons on immutable values. Never trust a declared narrow
destination before its own conversion succeeds. Avoid changing source syntax,
the wire format, dynamic write obligations or the default compiler profile.

Compare the same signed histories with and without the new pass.
Use boundary values, nested statements, rollback after writes, reused
slots, zero divisors, potentially trapping subexpressions and back edges.
Check the independent input corpus and the final linked image. A compiler
optimization is not a statement of equivalence between entire protocols.

At the end of the entry, discard its interval and expression tables.
Native functions have independent stack frames and may reuse generated
names. No caller fact can be applied to a same-named callee temporary.

## Six development decisions

| Work | Current evidence and remaining constraint |
|---|---|
| Typed intervals | Start with decoded u8 and u64 words. Infer only on immutable values. Preserve first-failure order. Signed and wide values retain their existing lowering and checks. |
| Redundant tests | Elide a comparison or an arithmetic guard only with a total interval proof. Match the exact three-way unsigned comparison emitted by the existing frontend. A successful ordered guard constrains its successor. |
| Repeated expressions | Reuse a materialized let only for a total expression on immutable operands in a dominating scope. Disable this reuse when the stack slot scheduler is active. |
| Shared code | Keep the existing native calls and outlining recipe constant. Inspect the final image after linking. Additional sharing and adaptive inlining require a separate measurement. |
| Register allocation | Profile physical frame instructions with the existing allocator held constant. Keep full dynamic write intervals and explicit close and clear operations intact. No allocator change is attributed to this experiment. |
| Adaptive decisions | Publish unchanged, improved and retained controls per program. Default to the previous compiler. A finite benchmark alone never licenses removing a check. |

Enable the pass explicitly with `compile_program(blob, typed_ranges=True)`
or `bundle(routes, typed_ranges=True)`. Use the same flag in the standalone
and linked write checkers. The optimized profile does not change the
language syntax, binary IR or source-level type acceptance.

## Rejected attempts and verification

An initial compact path reintroduced arithmetic identities after a proof.
FIFO dispatch grew by 8 bytes and the risk window by 16. The final rule
evaluates the left operand before removing an identity. Both now shrink.
A collision between a path-local fact name and the legacy branch snapshot
also broke fixed-layout programs. A dedicated legacy regression covers
both forms of conditional. The compiler keeps the old path by default.

The tests check both edges of the interval refinements with Z3 for selected
boundary constants over every unsigned 64-bit word. Other checks cover
first errors, nonzero divisors, zero iterations, slot reuse, rollback,
signed and high limb handling, storage mutation and linked write frames.
These are individual obligations and regression tests. A full compiler
correctness proof remains open.

See the [50-workload matrix](matrix/README.md) for the measurement
protocol, local commands and limits of the ecosystem comparison.

## Next contract · wide intervals, order and function reuse

After `require amount <= 1000 else 7001` on a u128 input,
`amount / 10` can use a single word. After an upper bound of 2^64 + 5,
the low word can still be 2^64 − 1. Only project a low interval from a
single high word. Never infer low-word ordering from a general comparison
of two pairs. Signed comparisons need their complete sign correction.
Keep it intact. The same unsigned rules can apply to magnitudes after
the existing signed conversion.

After `require available >= amount else 7002`, a checked subtraction of
these immutable words cannot underflow on the continuing edge. Forget
this order at a join if the check was local to one path. Two source
functions calling the same pure scalar native function on the same
immutable arguments can share its result only after the first call
has returned successfully. Preserve the original error path, all mutable
loads and the existing stack slot lifetime rules.

Use order transitively on a single path. If available >= reserved and
reserved >= amount, available - amount is safe. Give up the proof if
the traversal exceeds its fixed budget. Never reuse a path-local edge
after the branch or carry one into the next loop iteration.

In decode-first dispatch the message length is immutable throughout
selection. Load it once before reading the tag, retain it across variant
tests and keep the existing order of empty input, unknown tag, width and
account errors. Other dispatch modes may need r5 for an alias mask.
Compare individual transactions with the prior push as well as the
unoptimized control. An aggregate saving can hide a slower rejection.
