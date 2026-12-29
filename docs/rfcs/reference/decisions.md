# N0 decision register • review 03

Decision status: proposed rules for a reference interpreter. Read [the original 18 objections](../programs/limitations.md) and [the R0 implementation contract](interpreter.md). These decisions settle what the first evaluator must do. The external validation tasks remain open. An exclusion must be reported as unsupported before evaluating the body. It is never simulated as a success. An unmodeled response in a later supported host profile is Unknown.

## Local rules

**L02 • Outputs.** Separate the diagnostic site, symbolic failure, client status and optional producer-tagged bytes. R0 unit success has status 0 and no return bytes. A source-level read result must not silently become return data. Counterexample: returning the correct integer under a different producer breaks client behavior. Require a separate adapter and compare both producer and bytes before enabling typed returns.

**L08 • Aliases.** Preserve duplicate rejection in the main counter baseline. In the proposed native profile reject overlap of data roles when any one is exclusive. Allow two shared views only if both validate. Identity-only reuse must be declared and does not satisfy distinct-member requirements. Test (shared,exclusive) in both orders. The simpler rule of rejecting every repeated key prevents legitimate payer reuse. Do not silently broaden the baseline.

**L09 • Durable votes.** Bind a vote to council address, monotonically increasing sequence, immutable proposed value and expiry. Reject another vote from the same member. Clear all bits at execute or expiry. Fail on sequence exhaustion. A proposal with the same value at the next sequence must reject the previous approval. Membership changes require a versioned policy and are outside this fixed council.

**L10 • Arrays.** Permit constant projections only in R0, zero-based with index strictly below length. Reject invalid constants before evaluation. Writes invalidate all witnesses from that array. This may overreject independent elements. A field-sensitive replacement must demonstrate a rejected valid program and retain stale-read rejection. Dynamic indexing in main remains a compatibility requirement for later work.

**L11 • Arithmetic.** Check each operation at its explicit width. Widen operands before multiplication. Floor unsigned division, reject a zero divisor. No reassociation across division or a possible failure. Retain main's final-division quote for the comparison baseline. The early-rounding variant is a separate product policy. Test (1000,2000,100) and max-width witnesses. See [formula comparison](baseline.md).

**L14 • Error order.** Select a profile before execution. Preserve main's check order and precise codes in reproduction cases. Keep the proposed native order separate. A single global signer-first or dispatch-first rule fails one of the profiles. Compare simultaneous failures and compact status separately. Do not promise a universal Anchor mapping.

## Explicit host contracts • beyond R0

**L01 • Initialization.** For the initial lifecycle profile, distinguish absent, prefunded, initialized and malformed. Only absent is eligible for Fresh. Refuse prefunded as PrefundedUnsupported, initialized as AlreadyInitialized, malformed as InvalidState. No overwriting or implicit reinitialization. This makes prefunding a liveness blocker. A public deployment needs a reviewed prefunding path and funding/rent accounting. R0 starts with preexisting state.

**L03 • Time.** Read one trusted u64 slot per invocation. No caller-provided substitute or seconds conversion. Vesting unlock is inclusive, fill and approval expiry exclusive, refund and expiry execution inclusive, swap deadline inclusive. Test boundary minus one, boundary and plus one when representable. Missing slot evidence is Unknown in a slot-enabled model. Slot reads are excluded from R0.

**L04 • External records.** Dispatch by explicit profile plus expected owner and layout. No recognition by length alone. Restrict the initial token adapter to the legacy subset in the designs. Reject unknown extensions, layouts and versions before transfer. A correctly sized account with another owner must fail. Do not force the proposed native header onto existing accounts.

**L05 • PDA delegation.** Bind a derived privilege to program, state instance, versioned seed schema, bump policy, target, ordered roles and data for one call. Reuse requires fresh authorization. Only the host adapter derives the address. A saved key is no authority. Test identical keys with changed target and a changed action. Never emulate signing in R0.

**L06 • Call failure.** Calls use provisional state in source order. If leg two aborts, retain both attempted calls and restore application state to the transaction baseline. Never assume a locally rejected operation proves host rollback. A no-callback callee profile must exclude or explicitly model callbacks. Test actual account and payer outcomes separately under pinned host execution.

**L07 • Freshness.** End forwarded views before a writable call. Invalidate witnesses for every forwarded writable backing key even if bytes compare equal. A pre-call copy remains valid history. If either branch invalidates, revalidate at the join. A changed authority with identical balance refutes amount-only refreshing. R0 handles local revisions only.

**L15 • External assumptions.** Pin the modeled operation, program identity, fixture version, allowed effects, call inputs and prestate. Missing aligned responses give Unknown. Responses violating assumptions invalidate the fixture. Neither counts as a pass. A pinned address making a no-op transfer falsifies a conservation-only oracle. Require recipient identity and exact deltas.

## Application decisions • no implicit compiler guarantees

**L12 • Surplus.** Use recorded entitlement for grant and deal, live reserves for the market. A donation changes the next market quote but cannot enlarge an escrow claim. Never sweep a surplus without an explicit beneficiary policy. Test identical state bytes with changed vault balances.

**L13 • Closure and rent.** Keep terminal data immutable and addresses non-reusable for these designs. Reject close, recycle and sweep. The cost is locked rent and possible stranded deposits. Require a replay-resistant tombstone or equivalent policy plus independently checked recovery destinations before deployment. This is a deployment blocker, not a production solution.

**L16 • Identity.** Count distinct authorized keys with effective signer privilege. Do not infer distinct people or outer-transaction provenance. A forwarded signer can satisfy this policy. Applications requiring human identity or origin need separate evidence or must be rejected as unsupported.

**L17 • Wire commitments.** Freeze only the [two test profiles](interpreter.md) and the fixture envelope. Decline to invent tags, resource ceilings or numeric errors for the other designs. Before external compatibility claims require independent client encodings, invalid-length cases, seed bytes and budgeted execution. An instruction with matching amounts but different account order is a different request.

**L18 • Availability.** The council allows permissionless expiry and execution. No recovery override, and fewer than two available members can prevent progress. A provider may exit an active pool before a swap. The swap must observe inactive state and fail. Neither design guarantees completion. Require a separately approved recovery and exit policy for real funds.

## Closure criterion

Six local decisions, eight host boundaries and four application policies account for all eighteen issues. This classification is not an eighteen-test pass. Reopen a decision when its listed counterexample cannot be expressed or a reference implementation disagrees. The stop rule for expanding R0 is in [the baseline review](baseline.md).
