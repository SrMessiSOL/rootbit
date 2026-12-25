# RFC 0005 • split semantic IR from binary interchange

**Disposition: split the decision.** A typed IR needs an operational contract before it needs an encoder. The earlier proposal to defer binary interchange survives review. The suggested 20% performance threshold is arbitrary without a user workload, and cannot decide whether a binary language belongs in the product.

## What must the representation express?

Use the smallest model that can express ordered failure, shared backing identity, effects across calls and provisional state. It may be a structured tree or a graph. A single physical IR across the compiler is unnecessary if each boundary preserves the agreed semantics.

| Conceptual operation | Consumes | Produces | Required check |
| --- | --- | --- | --- |
| Resolve | Role positions, account map | Backing identities | Duplicate rules before mutable views |
| Validate | Identity, ABI, current state | Scoped view or failure | Correct owner, rights and decoding order |
| Read | Live view, field, state | Typed value | Matching generation |
| Checked arithmetic | Typed operands and control dependency | Value or ordered failure edge | Declared width and error origin |
| Write | Exclusive view, value, state | Successor state | Range, ownership and field locality |
| Invoke | Target, ordered metas, argument bytes, scoped privileges, state | New state, call observation or terminal failure | Visible prior writes and no silent privilege forwarding |
| Refresh | Post-call state, identity and ABI | New validated view or failure | No reuse of old authorization facts |
| Return | Live state and result | Provisional outcome | Transaction commit is outside this operation |

A state token here means a sequencing dependency, not an asset. It cannot by itself order two potentially failing arithmetic expressions. Represent those in ordered control flow even when neither writes memory. Conditional branches consume state on one path. Joins select the state produced by the executed predecessor. Loop headers must bind the initial and back-edge states explicitly.

## Hand trace A: quota

Start with available = 0, used = max u64, amount = 1. Evaluate the debit first. It fails, so credit is unreachable. A rewrite checking credit first returns the opposite diagnostic. If both failures map to custom error 1, only a source-level trace distinguishes them. The compiler may merge exits only to the extent permitted by the selected observation profile.

Second case: available = 1, used = max u64, amount = 1. Debit succeeds, credit fails. No partial application state is committed. Deferring the first write may be legal here if no observation intervenes. It cannot be generalized across a call.

## Hand trace B: escrow

Before CPI, token vault balance is 10, receiver balance is 2. Store copies of these amounts, close the views and request a fee-free transfer of 6 from a pinned token program with validated roles. A successful modeled call produces 4 and 8. Revalidate both accounts. Check exact deltas as well as total. A no-op also preserves the sum, so conservation alone cannot establish the requested payment. Reject if the callee changes a relied-on authority. If the caller then fails, distinguish the observed call from committed state.

## Hand trace C: branch and loop

One path forwards a writable account while another path skips the call. The continuation must not use a decoded pre-branch view without proving its validity on both paths. A loop carrying that view into the next iteration has the same issue. Require a fresh validation at a common continuation or separately valid incoming views. A pure integer phi node does not express that obligation.

## Reject these transformations unless justified

- Removing an unused checked expression whose failure is observable.
- Reusing a pre-call read after returning from an external writable call.
- Combining two roles solely because their declared layouts match.
- Moving checks across another error, event or invocation.
- Replacing checked math with wrapping arithmetic followed by an unrelated final range check.

## Strongest alternative

A direct interpreter over a small typed source tree might satisfy the initial reference requirement more cheaply than a new general-purpose graph. Compare both manually on A–C. Prefer the smaller abstraction if it identifies all failure points and stale views. Require an independent account-transition oracle so tests do not simply replay the lowering algorithm.

## Binary decision

Keep ABI bytes, emitted ELF, optional internal caching and public interchange separate. A local version-locked cache may be useful with a single consumer. It needs invalidation and validation, but no cross-version promise. A stable format requires independently maintained producers or consumers and demonstrated incompatibility or cost with a simpler export. A binary-first editing language also needs reversible source projection, stable review diffs, comments and recovery from incompatible versions. None of these needs follows from a successful compiler test.

Before revisiting a public format, record the blocked task, workload distribution, compatibility horizon, decoder limits, independently decoded results and the absolute user-visible latency or size budget. Compare equal information including diagnostics, versions and source maps. Reject the proposal if most time is spent elsewhere. No binary experiment or speedup is reported here.
