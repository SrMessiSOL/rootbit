# Conditional status handling for shared regions

## Expected behavior

In two checked routes that reuse a long calculation, keep the original
error status, output bytes and live inputs following the call. For a
second case, consider a repeated calculation with an explicit rejection
edge. A zero status must continue. A nonzero status must propagate to
the original caller even when the shared region ends just before a store.

An outlined region has no internal calls or early returns. The existing
lowering always appends a success return and one exit per failure. The
caller always branches on the result. If the closed region has no edge
to a failure label, its only possible normal return is zero. A VM fault
still aborts execution. There is no status left for the caller to check.

Keep the original inlining cost limit as an upper bound. Specialize the
stub only for calls already selected with typed ranges enabled. This
avoids turning a cheaper stub into a reason to replace short inline code.
Check a pair of independent calculations and a failure path in LiteSVM.

For a native loop with a maximum count of one, use the body inline.
Retain the zero-trip branch and the runtime bound check, if present.
The counter is private and immutable. After one trip a second iteration
is impossible. Test zero, one, excessive counts and an early break.
Keep the latch for every larger maximum.
