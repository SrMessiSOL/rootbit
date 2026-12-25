# RFC 0005 • Does Rootbit need a binary language?

Draft for review. Depends on 0002–0004. Recommendation: keep human-readable source authoritative, specify a typed semantic model, and defer a public binary interchange format.

## Separate four decisions

1. Authoring. Developers edit text and review source changes.
2. Meaning. A typed representation records values, identities, effects and failure order. It can live in memory.
3. Interchange. Independent tools may need to exchange that representation. A stable encoding creates a second input surface and compatibility obligations.
4. Deployment. Existing clients exchange ABI bytes. Solana executes emitted sBPF packaged in ELF. Neither requires publishing an intermediate binary.

A smaller intermediate file does not by itself reduce deployed size, rent or execution cost. An optimizer may improve the executable. Its contribution must be measured separately from serialization.

## What must survive lowering?

For the quota example, debit can fail before credit. Even if the final mathematical sum is unchanged, moving the credit check ahead of the debit changes the first failure. For a CPI, a local write may be visible to a callee before the transaction commits.

A minimal semantic record therefore needs typed inputs, backing-account identity, layout versions, ordered blocks, checked operations with explicit failure successors, effect dependencies, call privileges and return paths. Keep source locations associated with stable node identifiers. Preserve externally visible names and account order. Register numbers and byte offsets belong in later lowering stages unless the ABI makes them observable.

## Alternatives

| Candidate | Benefit | Cost or limitation | Current choice |
| --- | --- | --- | --- |
| Text plus in-memory typed IR | Easy review and freedom to change internals | External consumers need a supported query interface | Baseline |
| Versioned structured text export | Diffable, portable, easy to inspect | Requires strict rules for numbers, duplicate keys and ordering | First experiment if needed |
| Canonical binary export | Potentially smaller and faster to decode | Schema evolution, validation, debugging and dual decoders | Conditional experiment |
| Binary as source of truth with text projection | Structured editing without reparsing text | Review, merge, comments, diagnostics and recovery depend on tooling | Defer |
| Existing ELF alone | Real deployment artifact | Loses source-level intent, role names and proof assumptions | Retain for independent replay |

### Lessons from existing encodings

[BCS](https://github.com/diem/bcs) ties canonical encoding to a known type. [Borsh](https://borsh.io/) defines deterministic layout conventions. Neither chooses the meaning of an account effect or versions the Rootbit language for us. [WebAssembly integer encodings](https://webassembly.github.io/spec/core/binary/values.html) illustrate why valid bytes need not be unique. [Sierra](https://www.starknet.io/cairo-book/appendix-09-sierra.html) illustrates the usefulness of an intermediate semantic boundary. That lesson is independent of file format.

Canonical bytes can represent one normalized record. They cannot identify every pair of behaviorally equivalent programs. Reproducible builds also require the same source closure, flags, target, compiler and dependencies.

## Falsifiable decision procedure

First name two independent consumers with a real need for persistent interchange, for example an external verifier and a separate analysis tool. If both can operate on a query interface or existing artifacts, stop. A binary-first authoring language would additionally need an editing and review study.

If demand exists, freeze one candidate schema for the experiment. Compare strict structured text, compressed text and a binary encoding of the **same** records. Encode wide integers losslessly. Use tiny handlers, typical applications and generated large control-flow graphs. Hold out unseen programs. Publish raw sizes, compressed sizes, cold and warm decoding, peak memory, end-to-end tool time, error quality and implementation burden. Use the same machine, fixed toolchains, warmups and at least 30 measured runs per case. Report medians and tail latency. Never count serialization time as on-chain compute.

Pre-register the bottleneck and target before measurement. Suggested gate: at least 20% less end-to-end median time for a real consumer or a documented transport limit that compressed text fails. Require independent round trips, preserved error paths, readable diffs and no material regression on small inputs. These thresholds are proposals, not findings. If only microbenchmarks improve, retain the simpler option.

If a binary trial proceeds, require a versioned envelope, explicit limits on nesting and lengths, deterministic ordering, a rule for unknown mandatory features, rejection of noncanonical encodings and trailing bytes, and two independent validators. A decoder must recheck types, control flow and privileges. Never trust a serialized assertion of successful verification.

## Decision to revisit

What specific workflow would cease to work if the only public artifacts were readable source, ABI, an inspectable semantic dump and ELF? Until there is a concrete answer, avoid a permanent binary standard.
