# Exhaustive first-failed input partitions

The optional verifier API partition_admission=True does not change the Rootbit
program, IR, ABI, ELF, permission conditions or contract. It covers the original
domain with the first predicate that fails (including missing permission lanes)
plus the conjunction of all predicates. Each partition gets the same bounded
interpreter budget. The verifier must prove that the union of the partition
guards contains every input, that every partition reaches an exit or real local
call, and that each continuation covers its entire guard. All exits contribute
to OnlyIf, Works, Effect and Event obligations; no admitted-only proof is used.
A failed partition fails the complete certificate. There is a 256 partition
cap, no arbitrary widening or dropped unknown paths.

Independent allocation tests exercise actual linked code and the standalone
program; bad effect, missing route and a too-restrictive admission contract
must be refuted. Not an inductive loop invariant or variable-size/CPI proof.
This is optional proof scheduling, not a compiler optimization or a language
variant. The existing full proof and per-case replay controls remain.
