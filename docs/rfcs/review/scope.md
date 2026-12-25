# Product, authority, evidence and syntax

## 0001

**Narrow the hypothesis.** A general-purpose language is a long-term goal. It does not establish that language-level enforcement is more useful than a library. The first decision should concern developers maintaining a Solana instruction with an existing client. Holding client bytes fixed prevents a shorter but incompatible solution from winning on appearance.

Compare three treatments on the same task: idiomatic Anchor, Anchor with a small helper or lint, and proposed Rootbit. Use the same account layout, error expectations and forbidden changes. First compare code review with pseudocode clearly labeled. Measure implementation time only when all candidates run. Alternate task order and disclose prior experience. Do not score familiarity as a compiler property.

Ask reviewers to change an authority, detect an invalid role combination and identify a stale balance after a call. Reserve a fourth task from an external developer. Record missed mistakes, false alarms, manual checks and whether an existing client still works. A library wins if it detects the same material problems with comparable review effort and lower switching cost. Reassess the frontend if the only advantage is brevity.

Open objection: a migration task biases the result toward the incumbent. Include a fresh program as a separate cohort. Do not average away disagreement between cohorts.

## 0004

**Revise the authorization model.** A Signer is evidence of effective privilege in this invocation. It does not identify who signed the outer transaction. A forwarded signer and a PDA authorized by a caller may both satisfy a signer requirement. If the source requires provenance unavailable from the ordinary account metadata, reject that profile or demand explicit additional evidence.

| Proposed rule | Counterexample | Required resolution |
| --- | --- | --- |
| A valid signer can act | Bob signs for Alice's quota | Match the actual role key to the validated authority field |
| Passing a role read-only is always safe | It carries signer privilege into a call | Declare signer and writable delegation independently |
| Pinned target implies stable behavior | An upgrade changes transfer semantics | State assumptions about program version and recheck required postconditions |
| Two signer positions imply a quorum | The same authority appears twice | Count distinct authorized keys under an explicit policy |
| Re-deriving a PDA is sufficient | Correct address, wrong state authority or mint | Check PDA identity, ownership, layout and business relations independently |
| Checking a sum proves a release | Both balances remain unchanged | Require expected debit and credit, recipient identity and explicit fee treatment |

For any call, review the actual ordered account metas after resolving duplicates. Reject a role combination that implicitly broadens delegation beyond its declared ceiling. The propagation policy applies transitively to helper functions. A writable external account permits an owner program to perform authorized changes. It does not grant direct write authority to the caller.

For new PDAs specify a namespace, field encoding and bump policy. Distinguish validating an existing address from authorizing a specific invocation. A signer capability must have an explicit scope. Address equality cannot mint a signer. Preserve a separate compatibility policy for pre-existing seed conventions.

Acceptance requires successful and rejected examples for ordinary signers, forwarded signers and PDA signers, including mixed-role duplicates. Record delegated privileges at each call site. [Host CPI rules](https://solana.com/developers/docs/core/cpi/cpi-execution) and [PDA derivation](https://solana.com/developers/docs/core/pda/pda-derivation) constrain the design.

## 0006

**Revise the scoring system.** Replace a single match count with named comparisons. Results from different profiles are not interchangeable.

| Profile | Required observations | Possible false positive |
| --- | --- | --- |
| Source | Earliest semantic failure, typed outputs, provisional updates | Reference interpreter shares the lowering bug |
| Client | ABI bytes, success or error identity and index when exposed, declared return data and events | Same generic code hides a different check |
| Account | Full relevant account map before and after, including metadata and explicit fee treatment | An unauthorized attempted call rolls back |
| Composition | Ordered call targets, effective privileges, observations and state visible at each boundary | Same final state masks a stale intermediate read |
| Resources | Same pinned environment and budget, separately reported units and sizes | A cheaper program silently omits a required check |

Publish a row per fixture, profile and revision, including untested observations. Record expected discrepancies as discrepancies even when regression tests pass. For a runtime rule use independent host execution. For an application rule use an external specification or separately authored examples. Two implementations using the same generated field offsets do not independently validate layout.

Change one check at a time in a design trace. Swap failure order, omit signer binding, reuse stale state and substitute a no-op payment. State which observer must notice each change. If a mutation is invisible under the chosen profile, narrow the claim or strengthen the observer. A proof of conservation does not prove authorization, termination or recipient identity.

Acceptance requires a pinned corpus with reachable successes, boundary rejections, deliberate disagreements and independent reproduction. There is no meaningful global percentage while these scopes differ.

## 0007

**Keep the syntax decision open.** The proposed body guard and signature relationship put the same words in different execution phases. They agree in a narrow case only. Consider a handler that checks a time lock before checking authority in its body. A declaration evaluated before the body changes the first error when both checks fail. Moving a condition that depends on post-call state to the entry point can also change acceptance.

For initial testing, prefer explicit body guards for business checks. Permit declarative constraints only over validated entry inputs and immutable entry snapshots. Document whether they are obligations, runtime checks or both. Do not automatically convert between forms. Display generated validation order alongside source for reviewers.

| Task | Essential answer in both forms |
| --- | --- |
| Quota | Which key authorizes consumption and what happens after the second update fails? |
| Vesting | Which error is visible when both time and authority are invalid? |
| Escrow | Which program receives signer privilege, and when are balances refreshed? |

Have readers predict outcomes independently before showing traces. Separate incorrect predictions from preferences. Prefer the simpler single form if a second syntax increases disagreement. Require source locations for both the invalidating call and subsequent stale use. Avoid diagnostics that imply a compiler can infer entitlement from a field name.
