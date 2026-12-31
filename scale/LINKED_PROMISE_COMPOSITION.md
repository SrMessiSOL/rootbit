# Linked ELF call composition (experimental)

This experiment starts at the integrated #125 compiler revision
984e2487d49a669970eb4a5d5e8e90bd4b40ce04. It changes neither application source nor the code emitter.

## Expected behavior

For a selected fixed ABI, execute the supplied full ELF from PC zero.
At each actual first direct local call, retain the complete machine state:
path condition, registers, modeled memory, stack frames, return PC and
remaining branch budget. Check the prefix has not modified modeled fields
or emitted an observed event. Resume the same code at its actual relocated
target with this state. Execute the true return path, including nested
calls. Direct prefix exits remain in the proof. Independently establish
coverage of the prefix and of every continuation under its prefix guard.
No source-to-binary correspondence or hand-selected handler is assumed.
The resulting exit partition checks the original independent promises.

For each exit, specialize the violation predicate using conjuncts of its
own guard, preserving the guard in the solver query. In particular,
concatenated bit-vector equalities can be split into lanes. This is
path-local logical rewriting, not an emitter optimization. The formula
must preserve satisfying assignments; the test checks equivalence for
independent symbolic word cases.

## Controls and scope

Two routes with different effects, missing route, wrong effect, a direct
machine call/return fixture and guarded formula equivalence. Rerun all
prior certificate controls in Actions. Reports include actual observed
call, target, return PCs and coverage. Inline cases may have no call cut;
their actual exits remain in the prefix. Exact fixed ABI, supported machine
instructions, sufficient compute, successful clock where declared, and
the earlier call/loop bounds still apply. No new CPI, malformed layout,
precise error, rollback, inductive or history theorem is claimed. This is
composition by exact state transfer, not reusable arbitrary handler
summaries. Whether this reduces the large Core solver obligation is an
independent experiment, not a promised result.

Do not merge before independent review, generated distribution refresh
and verified commit signatures.
