# RFC 0001 • Language philosophy and scope

Draft for review. Depends on the [comparative study](COMPARISON.md).

## Decision proposed

Design for general-purpose Solana programs. Make the unit of reasoning an instruction that transforms explicitly supplied accounts. A developer reviewing a public handler should be able to identify its authority, writable accounts, possible calls, failure modes and observable effects without reading the backend.

Three responsibilities remain distinct: human source, typed semantics and machine execution. They do not require three public file formats.

## Constraints in order of priority

1. Preserve observable behavior, including failures. Reject unsupported constructs with a source location.
2. Expose authorization and effects at the program boundary. Keep layout details available to reviewers.
3. Permit independent client implementations using a versioned ABI description.
4. Measure size and compute only for behaviorally equivalent artifacts.

The first design profile includes typed state, checked integer operations, local helpers, explicit errors, bounded iteration, signers, derived addresses and constrained calls. These are targets. The current prototype covers only a smaller subset. Postpone arbitrary Rust translation, implicit heap allocation, recursion, universal Anchor error emulation and a public binary IR.

## Alternative and acceptance

Compare the same quota, vesting and escrow tasks against Anchor plus a library. Record time to first successful change, incorrect permissions left undetected, manual layout arithmetic, and ABI differences. Use readers who did not design the examples. Publish failures even if the existing approach wins. If Rootbit adds only syntax and cannot reveal additional mistakes or reduce manual reasoning, reconsider a standalone frontend.

Open question: should the first supported users be authors of new programs or maintainers of existing ones? Start with new handlers and require incremental client interoperability as a separate test.

## Five-program review • proposed clarification

A counter isolates the cost of a new language for a trivial task. A fixed council isolates durable authority without tokens. Compare both against Anchor plus a library before claiming an advantage. The [five designs](programs/README.md) exercise application behavior only. None establishes full lifecycle support or adoption. Reserve an external sixth task for independent evaluation.

## Review 03 • reference interpreter boundary

Preserve existing client and binary formats. The smaller profile does not establish parity. See the [decision register](reference/decisions.md), [R0 contract](reference/interpreter.md) and [main comparison](reference/baseline.md).
