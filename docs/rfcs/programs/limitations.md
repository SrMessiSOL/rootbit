# Decision ledger • what the five designs actually require

**Review 03.** [Review 03](../reference/decisions.md) records a scope decision and challenge for every row. Validation remains open.

These are open issues discovered in paper review. They are not a complete list of runtime risks. N0 is the proposed core in RFCs 0002, 0003 and 0005. The host operations in these examples are assumptions and do not silently expand it.

| ID | Witness and ambiguity | Proposed decision | Evidence needed to close |
| --- | --- | --- | --- |
| L01 | Every Create needs storage before the normal owner and layout checks can pass | Add a separate lifecycle entry contract or explicitly require pre-provisioned state | Empty, prefunded, initialized, malformed and repeated-create cases |
| L02 | Counter can return the right integer with incompatible bytes | Publish result layout, producer and stable numeric error mapping per ABI | Independent client decode including absent and wrong-producer data |
| L03 | Vesting, expiry and deadlines rely on time | Specify one immutable slot observation per invocation, plus exact comparison operators | Before, equal and after boundaries using pinned clock inputs |
| L04 | Token layouts do not carry the proposed native header | Require externally versioned, independently checked schema adapters | Raw legacy fixtures, malformed lengths, unsupported extension and wrong program |
| L05 | A vault signer can be forwarded to a different operation | Bind PDA derivation to state, call target, ordered metas, payload and lifetime | Wrong seed, mismatched vault, extra signer, reused capability |
| L06 | Two legal calls can produce a partial working result | Separate call traces from rollback and define callback restrictions | External reference with failed second leg and failed caller postcondition |
| L07 | A copied pre-call balance can be correct history but obsolete authority | Specify fresh views, fact invalidation and trace order at every writable call | Unchanged bytes, changed owner or authority, refreshed and stale reads |
| L08 | The same key may pay fees and authorize creation | Distinguish identity-only reuse from conflicting data access | Role permutations and runtime duplicates with different effective privileges |
| L09 | Approval bits survive beyond an invocation | Make proposal identity immutable, clear on transition, count distinct keys | Replay after expiry, duplicate signer, sequence overflow and two approvals in one transaction |
| L10 | N0 mentions arrays but leaves indexing and updates underspecified | Start with checked constant indices, explicit element revision and fixed bounds | Compile rejection for out-of-range constants, stale facts on array writes |
| L11 | AMM and vesting require predictable integer rounding | Specify operand widths, division and rounding at each step | Independent high-precision comparison and near-limit samples |
| L12 | A donated balance affects an AMM quote but not a vesting obligation | Define application-specific surplus rules. Do not infer entitlement from account balance | Donation before claim, fill, swap and after terminal state |
| L13 | Retained vaults and records lock rent and may strand funds | Keep the issue visible. Design closing, surplus disposition and replay protection together | Close/recreate and unsolicited deposit scenarios |
| L14 | First failing predicate can differ across adapters | Define stage, symbolic site and client code separately. Reject unsupported profiles | Two simultaneous violations per handler and recorded host error origin |
| L15 | A pinned target still needs behavioral assumptions | Require a named external-call contract or return Unknown in the model | Changed callee, incorrect deltas, account substitution and unmodeled behavior |
| L16 | Host privilege is not proof of independent humans | State the identity policy explicitly for threshold actions | Forwarded signer and repeated key scenarios, separate organizational review |
| L17 | The papers name roles and fields but are not a wire specification | Freeze tags, versions, seed bytes, role lists, return formats and resource budgets only after review | Client-owned golden vectors and budgeted replay |
| L18 | A permanent pending proposal and single-provider exit affect availability | Require application-specific liveness decisions before adoption | Lost keys, maximum expiry, withdrawal before swap and blocked payout |

## What to change first

First isolate an initialized Counter with no host extensions. Obtain independent expected outcomes for role errors, checked updates and rollback. Next model the fixed council and its approval lifecycle. It distinguishes current signer evidence from durable state without a token dependency. Then isolate slot reads and one checked transfer. Compose them in vesting and escrow before testing market arithmetic on top.

## What these examples do not justify

No case by itself requires an external binary IR, unrestricted recursion, arbitrary call targets or a universal Rust translator. The fixed-size council does not validate general collections. The rounded-fee market does not settle the precision needs of an existing AMM. Five hand-selected programs cannot establish generality or developer demand. Use a held-out program and an Anchor baseline before claiming a language advantage.
