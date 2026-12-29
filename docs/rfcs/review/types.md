# RFC 0003 • a typed field is a claim about bytes at a particular time

**Disposition: revise.** A nominal type name does not establish who owns the bytes, which version was decoded or whether the value remains current. A noncopyable wrapper cannot by itself prevent the same key entering twice.

## Separate four concepts

| Concept | Example | Established by | Invalidated by |
| --- | --- | --- | --- |
| Value | A copied amount or key | Decoding or computation | Never changes, but may become historical |
| Layout | Limits, version 1, fields at specified offsets | Selected ABI and validated length, tag and field encodings | Reallocation, incompatible version or mutation |
| Backing account | The actual keyed storage | Runtime role resolution | Scope ends with invocation |
| View | Exclusive access to a validated layout over that backing | Validation, access rights and borrow creation | End of scope, conflicting effect or generation change |

Proposed judgment: a view carries (key, layout version, access, generation, borrow scope). Read requires the current generation and an active borrow. Direct field write additionally requires exclusive access, effective writability and the executing program as owner. A view never grants signer privilege. Generation is a reasoning device. It need not occupy on-chain bytes.

## Two alias checks

Entry discipline: for distinct declared data roles sharing a key, allow only shared/shared in the initial profile. Reject shared/exclusive in either order, and exclusive/exclusive. Use role requirements for this rule, not just the union of runtime permissions. Repeated keys that are identity-only need a separate policy. A signer key may also denote the payer without creating two independent data views. Require explicit role reuse and check all obligations. If a rule requires two distinct people, check distinct authority keys explicitly.

Lexical discipline: even a single validated role may be borrowed twice inside helpers. Allow a temporary shared reborrow from an exclusive reference only while the parent is suspended. Prevent use of the parent until that reborrow ends. Disallow delegation of a live mutable view to another operation. An initial conservative implementation can reject ambiguous overlap and explain both source locations.

## Call boundary

End data borrows for accounts crossing a potentially mutating call. After success invalidate every forwarded writable backing identity, including aliases, even when the final bytes happen to compare equal. Reacquire only after validating current metadata, schema and relevant business relationships. Re-evaluate an authorization predicate derived from mutable state if a later action relies on it. Read-only snapshots may be used for before/after comparisons, never implicitly as current authority.

At a branch join, a view must be valid on every incoming path. If only one path executed a call that invalidated it, require reacquisition or split the continuation. At a loop back edge the same condition applies. A different variable name does not restore validity.

## ABI choices the original draft leaves open

- Separate native and imported wire profiles. For a native fixed record, use packed declaration order, explicit version and discriminator, checked offsets and exact total length. Imported layouts must supply their own schema. Never guess by size. Adding a field changes layout and requires a migration policy.
- Start with fixed-width records. Defer persistent variable-size enum payloads until size, inactive bytes and unknown-tag handling are specified. For bounded slices use checked multiplication before addition and require end at or before length. Test zero length at the end.
- Choose typed literals with representability checks and no implicit mixed-width arithmetic. For u8, 255 + 1 fails even if the destination is u16. Widen operands first to obtain 256. Propose rejection for a left shift losing high bits, and a separately named truncating operation. This may differ from earlier scalar semantics and requires an explicit compatibility test.
- Specify partial output behavior. Updating one field must preserve unrelated bytes in the chosen ABI, including permitted extension data. Reject unknown writable extensions unless preservation and invariant checks are defined.

## Rival designs and acceptance

A runtime-only borrow table can accept more dynamic patterns at compute cost. Static-only reasoning cannot generally decide distinct transaction keys. Prefer static enforcement of local lifetimes with runtime key checks at the boundary. Measure actual emitted checks before deciding whether to specialize.

Require negative cases for a shared/exclusive duplicate, returning a view into temporary input, use after a writable call on one branch, a helper retaining a view across resize, and an authorization field changed by a callee. Require positive cases for a shared pair, a snapshot comparison, a fresh borrow and a safe identity-only payer role. Missing diagnostics for any negative case block acceptance.

[Runtime duplicate semantics](https://solana.com/developers/docs/core/accounts/account-runtime) · [CPI data synchronization](https://solana.com/developers/docs/core/cpi/cpi-cost-model)
