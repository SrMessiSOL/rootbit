# RFC 0002 • define the observer before ordering checks

**Disposition: revise.** The draft conflates a successful handler, successful execution of an instruction and a committed transaction. An implementation that commits at each return and one that stages all writes can agree on simple examples and disagree on composition.

## Three boundaries

| Boundary | Input | Observation |
| --- | --- | --- |
| Handler | Already admitted invocation, ordered role positions and effective privileges | Success with working state, or typed source failure at a particular operation |
| Invocation | Handler plus runtime checks and nested calls | Runtime result, visible return data with producer identity, call tree and synchronized state if successful |
| Transaction | Ordered instructions, runtime feature set, fee and account context | Admission or processing stage, failing top-level index if available, final account map including runtime-managed changes |

A handler cannot assign a Rootbit error to a transaction that never entered it. A returned success is provisional. Application state after a failed transaction must be compared to the runtime rollback baseline, with fees and durable nonce handling recorded separately. Do not reconstruct this baseline by undoing just the last instruction.

Keep working account state by key, ordered positions by index, and effective privileges as supplied by the runtime. Preserve owner, lamports, data length, bytes and executable status. Include relevant environment reads such as slot and rent in the test fixture. Keep call-local diagnostics distinct from client-visible error values. A runtime abort may supersede a pending application result. Never fabricate a nested error code from logs.

## Proposed native order

Assume runtime admission and sufficient resources. Precedence below covers language failures only.

1. Resolve the dispatch tag, select the ABI version and decode exact arguments using checked lengths. Unknown tag wins over malformed fields. Reject unexpected suffixes unless the selected profile explicitly allows them.
2. Validate role count, map positions to keys and reject disallowed aliases. For variable lists, bound the count before expanding roles.
3. For each role in declaration order, check literal address, required signer, required writable, executable policy, expected owner and then layout. Within layout, check enough bytes for the discriminator, its value, the remaining length and field validity, in that order. A role must pass before advancing to the next.
4. Evaluate declared relationships in source order over validated inputs. Derived addresses belong here when seeds read decoded data. Reject cyclic dependencies at definition time. No mutation or external call during validation.
5. Execute explicit guards, checked operations and calls in source order. A checked operation has a success continuation and a failure continuation. No later effect runs on failure.
6. Before a call, make prior observable writes visible to the callee and release affected borrows. On success refresh forwarded writable accounts before any dependent read. On call failure abort this profile. No recoverable catch semantics.
7. At return expose provisional state to the caller. Let the runtime determine transaction completion.

A compatibility profile must declare its own precedence. For example, the earlier Anchor fixture checks owner before writable. A universal Anchor mode would conceal that difference. Native precedence is a proposal, not an existing Solana runtime guarantee.

## Distinguishing traces

| Trace | Expected under the proposal | Competing interpretation ruled out |
| --- | --- | --- |
| Role 0 fails owner and role 1 lacks signature | Role 0 owner | Global signer-first pass |
| Role 0 needs a seed from malformed role 1 | Role 1 layout before derived address | Derive from unchecked bytes |
| Same key in writable and read-only role, plus wrong owner | Alias before owner | First deserialize both |
| Caller changes 10 to 7, callee reads 7 and writes 4, caller reads again | Reads 7 then 4 | Deferred flush or stale cached 7 |
| Instruction 0 writes 8 to 6, instruction 1 writes 6 to 2 then rejects | Application value 8 after failed transaction | Restoring only to 6 |
| Callee succeeds, later caller guard fails | Attempted invocation remains relevant, application writes roll back | Equating rollback with no attempted call |
| Same handler with too little execution budget | Runtime outcome recorded separately | Assigning a deterministic business error |

For the call example assume legal ownership and privileges at each step, such as a permitted self-invocation. For an external token program use the owner program to perform writes. Do not model two unrelated programs as direct writers of the same data.

## Questions that block acceptance

- Is role and failure stage part of the client ABI or only diagnostic metadata? Recommend a stable per-profile numeric code table and separately versioned diagnostics. If two conditions map to one code, client equality alone cannot establish internal order.
- Which logs are contractual? Recommend declared application events and return bytes for an integration profile. Treat incidental logging and compute counts separately, while still testing execution under a pinned budget.
- Are return bytes consumed immediately after the intended call? Require caller-side producer and layout checks. A stale or absent value must never be silently interpreted as success.

## Host references

[Transaction pipeline](https://solana.com/developers/docs/core/transactions/transaction-pipeline) · [account identity](https://solana.com/developers/docs/core/accounts/account-runtime) · [CPI synchronization](https://solana.com/developers/docs/core/cpi/cpi-cost-model) · [modification rules](https://solana.com/developers/docs/core/accounts/modification-rules)

Acceptance requires independent traces for every row, including a transaction with two top-level instructions. A source-only interpreter cannot validate admission, synchronization or commit.
