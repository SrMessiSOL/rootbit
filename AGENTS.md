# Development branch

Read CONTRIBUTING.md, SECURITY.md and [the experimental status](STATUS.md) before beginning work. Keep changes on development branches until reviewed and explicitly approved for integration.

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

For principle 11 identify the exact property, the assumptions and the
point at which the proof holds. Keep the check whenever evidence is
missing or a write, call, branch or loop can invalidate a premise.
Always preserve observable errors, their order and account effects.

Carry these rules into follow-up prompts and implementation plans. Keep experiments
off main. Record the decision, failed attempts, evidence and remaining scope.
