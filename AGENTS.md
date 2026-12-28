# Rootbit development and review

Read CONTRIBUTING.md, SECURITY.md and [the current status](STATUS.md) before beginning work. Keep changes on development branches until reviewed and explicitly approved for integration.

## Compiler integration

Follow the [shared development line](INTEGRATION.md). While draft #95
is open, base overlapping compiler work on `experiment/linked-bounds`.
Compare the local and remote revisions before editing. Coordinate ownership
of shared files, use short-lived branches for parallel edits, and rerun
the affected suites together on the actual integration commit. Preserve
the signed history, old controls and unrelated local work.

## Standing language rules for every Rootbit task

1. Rootbit is the primary product.
2. Each supporting tool must solve a concrete language need.
3. Specify expected behavior before implementing a feature.
4. Design how that behavior should read naturally in Rootbit.
5. Check whether the current implementation already supports it.
6. Document limitations and seek a general solution.
7. Test the solution in a second independent program.
8. If that fails, revise the general solution and replay earlier cases.
9. Never condition an optimization on a specific program.
10. Protect existing advantages with regression tests.
11. If we have already proved mathematically that an operation is safe, why are we still paying to check it at runtime?
12. If a program must process a thousand records, which costs necessarily grow with those records and which grow because of a compiler limitation?
13. How little must a human read to understand what a program guarantees, under which assumptions and what remains unproved?
14. How would we demonstrate that our own compiler is wrong?
15. Are we measuring a language advantage or a difference between implementations?
16. Can an independent developer reproduce the result without having to trust us?

For principle 11 identify the exact property, the assumptions and the
point at which the proof holds. Keep the check whenever evidence is
missing or a write, call, branch or loop can invalidate a premise.
Always preserve observable errors, their order and account effects.

For principle 12 vary capacity independently of work performed. Compare
code size, successful and rejecting execution costs, and the first limit
reached. Report growth and regressions even when the average improves.

For principle 13 write the user-visible promise independently of the
implementation. Separate who may succeed (OnlyIf), when an allowed
request must succeed (Works), and the exact resulting state (Effect).
Review assumptions and missing history properties with the same care
as the code. Count implementation and promises separately. Keep test
observations, model proofs and statements about actual ELF bytes distinct.

For principle 14 derive expected results independently of the compiler.
Generate valid programs, run their actual ELF in a VM and compare the
first error, its position, committed state, fees, calls and rollback
where applicable. Include a known counterexample or a negative control
that would fail if both compiler profiles agreed on the same wrong result.
Keep a small reproducer for each confirmed discrepancy.

For principle 15 define the common workload, capabilities, ABI, input
distribution and observable effects before measuring cost. Use comparable
builds and document tuning, adaptations and missing operations. Report
unequal behavior separately. Attribute an advantage to the language only
when the comparison isolates it from implementation choices.

For principle 16 publish a repeatable command with the revisions, tool
versions, options, inputs or deterministic seeds and expected hashes.
Include per-case results, regressions, failed attempts and exclusions.
State which claims a fresh run can verify and which remain untested.

Carry these rules into follow-up prompts and implementation plans. Keep experiments
off main. Record the decision, failed attempts, evidence and remaining scope.
