# RFC 0002 • Execution and failure semantics

Draft for review. Depends on 0001. Proposed native profile, distinct from any specific Anchor version.

## Observable machine

An invocation receives program identity, instruction bytes, ordered role positions, effective privileges and a map from account key to backing state. State includes owner, lamports, executable flag, length and bytes. Repeated keys refer to one entry. Preserve position separately from identity. The runtime governs privilege aggregation and may reject a transaction before handler entry.

Model evaluation as (initial state, working state, ordered trace) producing either success with updated state or a failure. The trace records attempted calls, emitted logs and return data separately from committed account changes. Fees and runtime failures must be identified separately from handler outcomes.

## Deterministic native order

1. Decode dispatch, then arguments. Reject unknown tags and unexpected trailing bytes in the default profile.
2. Check role count and resolve keys. Reject conflicting aliases before creating views.
3. In declaration order check each role's address, required signer and writable flags, executable requirement, owner, discriminator, length and field decoding, where applicable.
4. Evaluate declared cross-account relationships in source order. Perform PDA derivations after all inputs are validated.
5. Execute statements left to right. A guard, checked arithmetic operation or call can terminate execution. The first failure wins. No optimizer may move a later failure ahead of an earlier one.
6. Publish pending writes before an external call that can observe them. Revalidate affected views on return. Commit requires successful completion of the enclosing transaction.

Default failure categories are Dispatch, Argument, Roles, Alias, Privilege, Layout, Authority, Arithmetic, User and External. Preserve role, stage and underlying error in diagnostic evidence. Numeric ABI mappings remain open. A compatibility profile must specify its own check order and codes. A single fixture cannot establish that mapping for every Anchor program.

## Example traces

| Input | Expected observation |
| --- | --- |
| Unknown dispatch and missing signature | Dispatch before account checks, assuming runtime entry |
| Read-only state with wrong owner | Writable failure in the native profile. The existing Anchor replay can differ. |
| First write succeeds, second overflows | Arithmetic failure, no committed account change |
| Callee succeeds, caller later rejects | Attempted call in trace, no committed application writes |
| Callee failure | Propagate failure. No source-level catch in the first profile. |

The alternative of buffering all writes until return breaks a callee that reads an earlier update. Compare both traces in a local bank. Open question: how to present nested runtime errors that cannot be represented as ordinary program codes?
