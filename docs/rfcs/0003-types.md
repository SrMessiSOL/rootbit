# RFC 0003 • Types, representation and borrowing

Revision 2, proposed N0 profile. [Execution](0002-execution.md) · [Review](review/types.md)

## Type grammar

```text
w     ::= 8 | 16 | 32 | 64 | 128
value ::= bool | u(w) | Pubkey | [value; n] | record(name, version)
role  ::= identity | signer | program(key) | shared(record) | exclusive(record) | externalWritable(record, owner)
local ::= value | view(role, mode, scope) | scopedSigner(schema, scope)
mode  ::= shared | exclusive
```

Values copy by value. Records have unique field names, nominal identity, finite size and no recursive containment. Array lengths are positive constants. The record dependency graph must be acyclic. Only values cross persistent or argument byte boundaries. Signer roles are checked host evidence. Neither byte decoding nor casting a Pubkey can produce signer authority. A scoped signer cannot be returned, persisted, duplicated or silently forwarded. API support for creating such a capability requires an explicit derivation contract under RFC 0004.

Defer dynamic slices, heap allocation, generics, variable enum payloads and implicit numeric conversions. This narrows the earlier draft. No inference about their semantics follows from N0.

## Wire representation

Define size(bool)=1, size(u(w))=w/8, size(Pubkey)=32, size([T;n])=n×size(T), size(record)=sum of field sizes. Use mathematical sizes and reject layouts exceeding the selected target's declared limits. Arrays use successive elements. Records contain packed field bytes in declaration order. Offsets are sums of preceding sizes. No implicit padding. Unsigned values are little-endian. Bool admits only 0 or 1. Keys are opaque 32-byte values.

N0 top-level state data = declared 8-byte discriminator || little-endian u16 version || record payload. Nested records have no repeated header. A manifest uniquely maps each (expected owner, discriminator, version) to one complete layout, including nested types. Reject conflicting declarations. No layouts may be selected by size alone. The chosen header is a design candidate, incompatible by default with headerless prototypes and many imported accounts. Require an explicit adapter for other layouts.

Decode in order: at least 8 bytes, tag equality, at least 10 bytes, version equality, exact total size, valid fields recursively in declaration and array order. No unchecked read precedes its length test. A field update preserves the header and every byte outside its declared range. A change in nested representation requires a distinct enclosing schema version. Unknown versions fail closed.

## Static and dynamic judgments

Γ maps names to types. Δ contains live views and scoped privileges. Φ contains checked predicates and their backing dependencies. Σ is the role and layout manifest. Use Γ;Δ;Φ ⊢ e : T for pure typed expressions and Σ;Γ;Δ;Φ ⊢ s ⇒ Γ';Δ';Φ' ! E for statements. E is an upper bound on possible effects, not permission to perform them.

| Rule | Premises | Conclusion |
| --- | --- | --- |
| Value | Γ(x)=T, T a value | Reading x yields T with no borrow |
| Compare | Equal value types for equality, same unsigned width for ordering | bool result, no implicit widening |
| Arithmetic | Both operands have identical u(w) | Result u(w), possible Arithmetic failure |
| Guard | p:bool | Success adds p with its dependencies, false terminates |
| Borrow | Validated data role, compatible live loans, requested mode allowed | Fresh view bound to backing identity, layout, scope and generation |
| Read | Live view of R and field f:T in R | A snapshot value T |
| Write | Live exclusive view, writable local state owned by the executing program, matching field type and required predicates | Write effect and invalidation of facts depending on that field |
| Invoke | Resolved callee, explicit metas, allowed privileges, no live forwarded views | Call effect and invalidation of writable dependencies, as in 0002 |
| Return | Return expression is a value | No view or signer escapes |

N0 accepts guards over immutable snapshots as historical comparisons. A snapshot of a mutable field cannot establish a current-state predicate without a still-valid dependency witness. Model each read with an origin (key, field, generation, field revision). Increment field revision on local writes. A callee may affect any field of a forwarded writable key, so advancing the generation invalidates all previous origins for that key. A conservative checker may discard more facts and demand a fresh check.

The manifest must separately declare application predicates required for protected writes or calls. Their truth is checked before the protected operation. Under this proposal, missing a declared witness blocks that operation. A missing policy cannot be inferred from a field named authority. Distinguish explicit public access from a missing declaration. Auditing the adequacy of the policy remains necessary.

## Arithmetic

For +, − and × compute the mathematical result r. A result outside 0 ≤ r < 2^w yields Arithmetic.Range. Unsigned division floors and remainder is Euclidean. A zero divisor yields Arithmetic.Zero. No implicit wraparound. Type literals from their expected width and reject out-of-range literals. A checked cast to a narrower width has the same range rule. Widening requires an explicit conversion. Bit shifts remain outside N0 until their loss semantics are agreed.

Example: adding 1 to 255 at width 8 fails before a subsequent cast. Converting both operands to u16 first yields 256. A compiler cannot choose the width from the destination after the fact.

## Identity and lifetime

Runtime resolution ρ maps role positions to backing keys. For two data roles i and j with the same key, reject at entry if either demands exclusive access. Shared/shared is allowed. Identity and signer roles do not create byte views. Repeated identity roles require explicit reuse in the manifest. Distinct-authority policies count distinct keys. Program/data overlap is rejected in N0.

An externalWritable role permits forwarding to its declared owner with the approved writable privilege. It grants only shared local reads. Treat it as exclusive for entry alias conflicts.

For each key k the loan set L(k) must be empty for an exclusive borrow. A shared borrow requires no exclusive loan. End releases a loan. No implicit reborrowing in N0. Local lexical scope exit ends its loans. Runtime identity checks discharge facts that source names cannot establish. Reject unresolved conflicts.

At a branch join, retain only facts and loans valid on every continuing predecessor. Require branch-local loans to end first. If one arm ends a loan and the other leaves it active, insert an explicit end on the latter edge or reject. Never drop a live loan from bookkeeping while retaining its use. A fresh borrow after a possible call must validate the current record. A pre-call authority field must be read again before using its relationship as present authority.

## Falsification criteria

A duplicate shared/exclusive pair must reject in either order. Two shared aliases must be usable. A snapshot must still compare as a historical value after CPI. It must not be usable as a current authorization witness. A metadata-only signer must not confer data write access. A stale view on only one branch must not survive a join. [Vectors](formal-vectors.md) distinguish these cases.

Open decisions: whether explicit headers justify their cost, how to express nontrivial policy predicates, how much field-sensitive tracking improves usability, and how adapters certify their decoding rules. These judgments are a paper design. They have no mechanized soundness proof.

## Five-program review • proposed clarification

The [council](programs/multisig.md) needs fixed-array projection and update. Proposed rule for review: for [T;n] and constant i, accept only 0 ≤ i < n. The field byte offset advances by i × size(T). A write requires the enclosing exclusive view and invalidates the whole array's dependent facts initially. The [market](programs/amm.md) requires explicit widening before multiplication. The fee rounding order changes observable amounts. Imported token records cannot be decoded as native N0 headers. Keep adapters explicit. See L04, L07, L10 and L11.

## Review 03 • reference interpreter boundary

R0 uses exact packed fields and checked u64 updates. Array rules remain outside the first evaluator. See the [decision register](reference/decisions.md), [R0 contract](reference/interpreter.md) and [main comparison](reference/baseline.md).
