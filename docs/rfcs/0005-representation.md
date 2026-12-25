# RFC 0005 • Typed semantic model and representation choices

Revision 2, proposed N0 profile. [Execution](0002-execution.md) · [Types](0003-types.md) · [Review](review/ir.md)

## Part A • What any implementation must preserve

The semantic model is an abstract transition system. A structured interpreter, graph IR or direct generator may implement it. No new VM, public encoding or second compiler is required by this proposal.

**Judgment.** Given manifest Σ, well-typed body P, admitted input I, initial state W and host responder H, write ⟨Σ,P,I,W,H⟩ ⇓ O for the outcome in RFC 0002. If the model cannot supply a necessary host observation, the comparison is inconclusive. Do not count two Unknown results as a match.

**State.** A block takes typed values and a world token ω = (W,G,F,L,Φ,T). W is working storage, G maps keys to generations, F maps fields to local write revisions, L tracks live loans, Φ holds checked predicates with dependencies and T is the trace. G and F begin at zero. These are reasoning devices. Emitting them as on-chain fields would change the ABI.

**Control.** A block is a sequence of operations and a terminator. Terminators are jump, branch, return, fail and host abort. Only the selected edge transfers the current world. Each potentially failing operation has a success continuation and a terminal error edge. The error edge retains the site, reason and trace. Terminal edges have no usable successor world. N0 graphs are finite and acyclic. Cycles require a separate progress and cost rule before admission.

| Operation | Operational obligation |
| --- | --- |
| resolve / validate | Follow the lazy first-failure order from 0002. Never dereference an unchecked role. |
| borrow / end | Update L by backing key. A handle is valid only within its scope and generation. |
| read(v,f) | Yield current typed bytes decoded as a value with origin (k,f,G[k],F[k,f]). |
| checked(op,x,y,w) | Evaluate at width w. Preserve first failure even when result is unused. |
| guard(p,e) | On success extend Φ with p and origins. Otherwise stop with e at this site. |
| put(v,f,x) | Replace only f, advance its revision, invalidate dependent facts and append the write observation. |
| call(target,metas,data) | Consume the current world, expose prior writes and record the actual delegated privileges. Apply H once. Advance G on all forwarded writable keys after success. Remove affected facts and require fresh validation. |
| join | Select a predecessor's entire world at runtime. Static facts must be justified on every continuing predecessor. Never merge account bytes field by field from different paths. |
| return | Produce provisional state and result. The enclosing host decides commitment. |

### Well-formedness

Every use has a dominating definition, every edge supplies its target's argument types and all success paths terminate. A state-consuming step uses the latest world on that path. Mutually exclusive edges may transfer the same incoming world. An old world cannot be resumed after a call. A branch joining a refreshed and an unrefreshed path cannot reuse an invalidated view. Every protected effect checks both a declared ceiling and live authority. Unknown callees require explicit assumptions or conservative effects.

The compiler may infer effects of a sequence by union, and of a branch by union of both arms plus the predicate. This summary is only an upper bound. It loses order, multiplicity and conditionality. Two ordered calls cannot be replaced by one merely because the inferred sets coincide.

### Worked transition

Take available = 1, used = max u64, amount = 1 with a public update policy and an exclusive validated state view.

1. Read available and subtract 1. The result is 0.
2. Write available = 0 to working state ω1. The first field revision increases.
3. Read used in ω1 and add 1. Fail at credit with Arithmetic.Range.
4. Return no successor world. Under the failed transaction observation, application fields remain (1, max u64). The internal trace still contains the first write.

A backend may suppress the temporary store for a client-only profile if it preserves all required observations. If a call that reads available intervenes, the callee must see 0. A proof against final bytes alone cannot justify the rewrite.

### Equivalence is indexed by an observer

For source P and candidate Q under related initial states, define P ≈[D,π] Q iff for every admissible input and aligned host behavior in domain D, both have defined outcomes and π(O_P) = π(O_Q). Align host responses by request and visible pre-call state, never merely by ordinal position. A missing response leaves the obligation open. A finite replay establishes agreement for the tested domain only.

- Semantic projection compares source sites via a declared mapping, typed result, first failure and logical effects. Compiler instrumentation may be needed to recover internal observations.
- Client projection compares ABI-visible result, code and error position when exposed, declared events and producer-tagged return bytes.
- State projection compares the full relevant account map at the same boundary with a specified runtime rollback policy.
- Composition projection compares ordered target, payload, account identities, delegated privileges, state visible at calls and outcomes.
- Resource tests pin runtime and budget separately. Equal effects assuming unlimited resources do not establish equal behavior under a finite limit.

Use client, state and composition together for a migration claim and name the resource assumptions. Preserve source semantics for language implementation claims. Numerical equality of generic error codes cannot prove check order.

### Disproving examples

1. Removing an unused checked operation can erase a failure without changing a returned value on other inputs.
2. Replacing transfer by no-op preserves total balance but violates both recipient delta and call observations.
3. Moving a guard before a failing call can keep account bytes unchanged while changing error origin and call trace.
4. Treating a host response as a pure function of instruction bytes ignores account state and effective privileges.

Acceptance requires a second reader to derive [the same traces](formal-vectors.md) and identify which projection distinguishes every mutation. The reference must not import the compiler's own layout or effect logic.

## Part B • Does Rootbit need a binary language?

Keep text as the authoring format. Separate a disposable, version-locked cache from stable external interchange. Reopen standardization only with an identified consumer and a measurable workload. The following alternatives concern representation, independently of the semantics above.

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

Pre-register the bottleneck and target before measurement. Use a workload-specific absolute latency or transport budget agreed by the consumer. Require independent round trips, preserved error paths, readable diffs and no material regression on small inputs. If only microbenchmarks improve, retain the simpler option.

If a binary trial proceeds, require a versioned envelope, explicit limits on nesting and lengths, deterministic ordering, a rule for unknown mandatory features, rejection of noncanonical encodings and trailing bytes, and two independent validators. A decoder must recheck types, control flow and privileges. Never trust a serialized assertion of successful verification.

## Decision to revisit

What specific workflow would cease to work if the only public artifacts were readable source, ABI, an inspectable semantic dump and ELF? Until there is a concrete answer, avoid a permanent binary standard.

## Five-program review • proposed clarification

The [market](programs/amm.md) can change its quote after a donation even though the pool record is identical. Include every external read in dependencies. [Escrow](programs/escrow.md) requires two ordered calls with separate failure continuations. A single unordered write set cannot distinguish them. [Vesting](programs/vesting.md) requires the slot in the environment. These are semantic obligations. Neither a new file format nor a graph implementation follows from them. A missing external response remains Unknown.

## Review 03 • reference interpreter boundary

Preserve existing .rbb support. Do not use its lowering as the independent source oracle. See the [decision register](reference/decisions.md), [R0 contract](reference/interpreter.md) and [main comparison](reference/baseline.md).
