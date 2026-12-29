# RFC 0006 • Verification and evidence

Draft for review. Depends on 0002–0005.

## Claims attach to boundaries

| Claim | Required evidence | Remaining assumption |
| --- | --- | --- |
| Source rejected before emission | Negative source case with expected diagnostic and no new artifact | Parser and type checker coverage |
| Model satisfies a property | Stated preconditions, invariant, reachability witness and checked obligations | Fidelity of the model |
| Translation preserves behavior | Independent decoding of actual output with a relation to the source transition | Supported instructions and runtime model |
| Tested execution matches | Same inputs, effective privileges, environment, errors and account changes | Finite sample and runtime configuration |
| Independent reproduction | Another maintainer rebuilds and reports discrepancies | Reviewed revision and environment only |

A passing test, a proof over a model and a proof about emitted bytes answer different questions. Record each separately as supported, contradicted, unknown or outside scope. A strict request for a property fails if evidence is missing or inconclusive. A timeout cannot be a pass.

## Shared design exercises

These are proposed tests. No results are claimed.

| Program | Expected success | Distinguishing failure |
| --- | --- | --- |
| Quota | (available 9, used 2), consume 4 gives (5, 6) | (1, max u64), consume 1 leaves both unchanged after credit overflow |
| Vesting | At unlock time, authorized claim of 3 from 5 leaves 2 and increments claimed by 3 | One tick early plus wrong signer returns authority failure first if the time guard follows authorization |
| Escrow | Release 6 from 10 to a recipient holding 2 yields 4 and 8 under a pinned fee-free transfer model | Callee succeeds but postcondition fails. Transaction rolls back application writes including callee effects |

Add alias, wrong program, truncation, stale view, unexpected fee and wrong signer variants. For each, record original and final full accounts, payer fees separately, return data, invoked targets, privileges and error origin. Compare success and rejection. Do not use emitted code to generate its own expected result.

## Artifact record

Record revision, source and fixture digests, command, compiler version, ABI and semantic profile, runtime features, emitted ELF digest, reference origin, test seeds, assumptions, exclusions, result and reviewer. A changed operand, removed precondition or stale ELF must invalidate the corresponding evidence. Repeat with renamed identifiers and unrelated handlers to detect narrow special cases.

For external calls, prove obligations conditionally against a named callee contract or treat writable effects conservatively. Recheck read assumptions after calls. For loops, supply initiation, preservation, exit and progress conditions or explicitly report a bounded result.

Open question: which obligations should block experimental releases? Begin with reproducible execution and failure preservation for every advertised example. Independent review remains open.

## Five-program review • proposed clarification

[Finite calculations](programs/calculations.md) are design evidence only. They assume atomicity and do not run the host. Track the [18 open issues](programs/limitations.md) against an independent oracle. Preserve the previous simple release case as a separate fixture. The bilateral escrow in this revision has different roles and two calls. Never combine their results. No successful calculation counts as a compiler or runtime pass.

## Review 03 • reference interpreter boundary

Report observed outcomes separately from fixture expectations. Final state alone misses error precedence. See the [decision register](reference/decisions.md), [R0 contract](reference/interpreter.md) and [main comparison](reference/baseline.md).
