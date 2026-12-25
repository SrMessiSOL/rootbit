# RFC 0002 • Operational semantics of the native core

Revision 2, proposed. [Review and counterexamples](review/execution.md) · [Types](0003-types.md) · [Transition model](0005-representation.md)

## Scope and assumptions

Define one small profile, N0. Given the same admitted invocation, declarations, initial state and host responses, an implementer should be able to predict the same ordered effects and failure. N0 covers fixed records, explicit authorization, checked integer updates, conditionals and synchronous external calls. No initialization, resizing, direct lamport movement, exceptions, recursive calls within the language, or implicit account creation. Excluded operations are unsupported, never successful no-ops. Compatibility with another ABI requires a named adapter.

This specifies the intended language. It does not describe a deployed ABI or claim the prototype implements these rules.

## Domains

- K = 32-byte keys. Bytes = finite byte sequences. Nat = nonnegative mathematical integers.
- Account = (owner:K, lamports:u64, executable:bool, data:Bytes, opaque:Bytes). Length is derived from data. Preserve host metadata in opaque.
- W is a finite partial map K → Account. A key has one backing entry regardless of how many roles name it.
- I = (program:K, payload:Bytes, positions:Seq K, privilege:K → {sign,write} subsets, environment). Privileges are effective host input. Roles do not create them. Environment fixes feature set, relevant external reads and resource policy.
- H is a partial responder for admitted external calls. Its input includes the full request, current working map and prior trace. An absent response means unresolved evidence. It is neither success nor a language error.
- A configuration is ⟨control, locals, W, generations, fieldRevisions, liveViews, facts, trace⟩. Generations and revisions start at zero per key. Trace is an ordered sequence. Internal events are diagnostic observations, not necessarily on-chain logs.
- Outcomes are Return(W, value, trace), Fail(site, reason, trace), HostAbort(origin, detail, trace), or Unknown(obligation). Unknown is a modeling result only. A runtime failure is never inferred from missing evidence.

A failure exposes no successor working state to the caller. Keep earlier trace events for review. Returning W does not commit a transaction.

## Entry relation

A declaration supplies unique 8-byte instruction tags, ordered fixed arguments, ordered roles, a list of relationships and a body. Reject duplicate tags or names before execution. N0 instruction bytes are tag followed by packed arguments in order. No suffixes. The account schema is in RFC 0003.

Define first(checks) as the least index of a false predicate, or success for the empty list or all true. Evaluate checks lazily. No check may read data whose bounds have yet to be established.

| Phase | Checks in order | Failure site |
| --- | --- | --- |
| 0 | Host admits the invocation | Host result only |
| 1 | At least eight bytes, known tag, exact argument length, valid fields in declaration order | Dispatch.Short, Dispatch.Unknown, Args.Length, Args.Field(i) |
| 2 | Role count, all positions present in W, alias policy of RFC 0003 | Roles.Count, Roles.Missing(i), Alias(i,j) |
| 3 | For each role i in order, complete every applicable check before starting i+1 | Role(i,check) |
| 4 | Cross-role predicates in declaration order over validated inputs | Relation(i,reason) |
| 5 | Body in source order | First reached failing operation |

Choose the lowest offending position, or lexicographically first pair i < j. Phase 3 checks literal address, signer, writable, executable policy, owner, then record decoding. Skip only checks absent from that role's declared schema. An identity role exposes the key and required privileges only. External program roles must be executable and pinned in N0. Cross-role relationships cannot mutate or invoke. A dependency on an unchecked relationship or a dependency cycle is ill-formed. A false signature-to-key relation yields Authority. Derived addresses use a specified host derivation and seed schema. Missing derivation semantics yield Unknown.

Example: for roles [state, actor], state lacking write permission wins over a missing actor signature. Wrong state owner wins over a missing actor signature if write permission is present. No such priority is claimed when the host refuses admission.

## Small steps

Write C → C' for one successful step and C ⇓ E for a terminal outcome. A step updates only named components. For a sequence P followed by Q, step P until normal completion, then enter Q. Any terminal failure, abort or unresolved obligation stops the sequence. A return ends the handler. Expressions evaluate operands left to right. The first failing operand determines the outcome.

| Construct | Transition |
| --- | --- |
| require(p,e) | Evaluate p once. True advances. False terminates with Fail(site,e,trace). |
| let x = a | Bind the evaluated immutable value. No name rebinding in the same scope. |
| read(v,f) | Require a current readable view. Decode the declared field from W at its offset. |
| write(v,f,a) | Evaluate a, require the exclusive view and applicable authority, replace exactly the field bytes and append Write(key,field,old,new). |
| if p then P else Q | Evaluate p once, execute only the selected arm, then continue if it completes. |
| invoke(req) | Apply the call rule below. |
| return a | Evaluate a, end local views and return the working map and value. |

Static violations are compile errors. A failed dynamic entry predicate is a language failure. A supposedly well-typed operation reaching a stale view is a model or implementation defect, never permission to proceed. N0 has no implicit catch or cleanup effects. Integer rules and fact invalidation are defined in RFC 0003.

## Call rule

Resolve all arguments and ordered account metas. Check every requested privilege against the declared effect ceiling and available host privileges. A caller-derived signer requires separately validated scoped authority. N0 forbids repeated forwarded keys and dynamic target selection. End views of forwarded accounts. Append Call(target,metas,payload) and supply the current W, including prior writes, to H.

- Absent response → Unknown. An out-of-contract response invalidates the assumed model. Do not silently repair it.
- Host failure → append Abort and terminate with HostAbort. Do not remap an unknown host error to a convenient user code.
- Success → receive W', producer-tagged optional return data and nested observations. Only forwarded writable keys may differ in the modeled account map. This is a necessary frame condition, not proof of host legality. Require a host-valid response. Append nested observations and call return. Increment generations and kill dependent facts for every forwarded writable key, even on identical bytes. Resume without automatically reacquiring a view.

Consume return bytes only with explicit producer, presence and layout checks. A callee's intended business outcome remains a separate assertion.

## Commit relation

Let B be application state before instruction 0. For each admitted top-level instruction, feed its provisional return state to the next one. The host can reject a provisional result. Complete success yields the final host-accepted state. A failed transaction yields the host rollback result for B, never the input to just the last instruction. Keep runtime-managed fees, nonce changes and rejected admission distinct from program data. Do not model all rejected submissions as processed transactions.

Example: application value 8 → 6 in instruction 0, then 6 → 2 followed by a failing guard in instruction 1. The application value is 8 after rollback. Neither 6 nor 2 is a committed result.

## Acceptance boundary

A symbolic error site is not a numeric ABI promise. Compare source behavior, client outcomes, account effects and call traces separately. A failed transaction with a call attempt differs from an early rejection under the trace profile. Native error numbers, host serialization, runtime resource failure precedence and the complete external-call contract remain open. [Review vectors](formal-vectors.md) specify first discriminating cases.

Host background: [transaction pipeline](https://solana.com/developers/docs/core/transactions/transaction-pipeline), [account identity](https://solana.com/developers/docs/core/accounts/account-runtime), [CPI synchronization](https://solana.com/developers/docs/core/cpi/cpi-cost-model).

## Five-program review • proposed clarification

Creation cannot satisfy ordinary initialized-state validation. Keep Fresh outside N0 until a separate creation signature, initial ownership policy, prefunding rule and retry result are specified. For time-dependent profiles bind Now to one trusted slot observation. Specify inclusive vesting unlock, exclusive escrow fill deadline and inclusive swap deadline per application. A token transfer followed by a later failed transfer must leave the first attempt in the composition trace and no committed application delta. See [vesting](programs/vesting.md) and [escrow](programs/escrow.md), L01, L03 and L06.

## Review 03 • reference interpreter boundary

Select error order by ABI. Unsupported host effects must never succeed silently. See the [decision register](reference/decisions.md), [R0 contract](reference/interpreter.md) and [main comparison](reference/baseline.md).
