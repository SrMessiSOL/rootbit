# Partitioning complete symbolic execution obligations

First establish complete exit coverage as before. Then OnlyIf, Works,
Effect and Event are universally checked for each individual exit; a
counterexample in any exit refutes the claim. Each check is equivalent to
checking the disjunction of the same predicates (Works uses complete
coverage and deterministic execution). UNKNOWN is never accepted. The
failure message identifies the precise stage or exit. This is a general
SMT scheduling change, not an optimization, new language or new axiom.
The full existing promise suite includes independent wrong effects,
wrong event, missing routes and bounded-loop negative controls.

The second partition also checks each declared post-state field separately
inside every exit. Identically preserved fields simplify away; the claim
still requires all remaining failure predicates to be UNSAT. Failure labels
identify the specific field and exit. No property is removed.
