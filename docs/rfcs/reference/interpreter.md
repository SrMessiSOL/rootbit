# R0 • first reference interpreter contract

Proposed revision 3 of the N0 design. R0 names the first implementable subset. N0 describes a wider research target. These rules control only the fixture reader and evaluator. They do not change an existing release, wire format or compiler. [Corpus](cases.json) · [decisions](decisions.md) · [baseline](baseline.md)

## Mission and isolation

Implement a small off-chain evaluator of ordered typed transitions. Start from the two hand-written manifests below. Decode independently using ordinary integer and byte operations. Do not import the frontend, binary decoder, code generator, simulator, solver model or generated account offsets. There is no parser for arbitrary .root files in R0. An external harness can later compare separately compiled artifacts. Use reusable primitives for decoding, ordered checks, field updates and rollback. Profiles select declarations and ordered operations. The evaluator must never dispatch on test ID or expected result.

First deliverable: read one UTF-8 JSON document, evaluate cases independently in array order and emit one JSON array of result objects. Strip the expected object before evaluation. Compare results outside the evaluator using structural equality, ignoring object key order. A malformed document is a harness error with no results. An execution failure produces a result and does not stop later cases.

## Fixture envelope

Root object has exactly format = "rootbit.r0.1" and cases, a nonempty array. Each entry has an initial object (defined below), unique nonempty string id, string profile, nonempty tx array and expect object. Duplicate JSON keys, unknown fields, negative or fractional amounts and malformed encodings are invalid fixtures. Every tx item describes an admitted invocation with exactly:

- data: even-length lowercase hex, including the possible empty string. Decode raw bytes before checking the selected ABI.
- roles: ordered array of role keys taken from S, A, B. These denote 32 bytes of 01, 02, 03 respectively. Program P is 32 bytes of 04. No base58 or string comparison of real addresses is implied.
- signer and writable: arrays of distinct keys from roles. Effective privileges are per invocation and key. The fixture supplies them after host admission. This is a semantic test envelope, not a Solana message encoder.

Each entry additionally has initial = {owner, data}. owner is P or B. data follows the same hex rule. S is the sole application record. A and B are present identity-only accounts with no accessible data. All omitted metadata is immutable. This envelope does not model account absence, fees, rent, program loading, host resource limits or actual signature validation. Unsupported profile names yield Unsupported without executing tx. Exactly one profile is used throughout a case.

Result has exactly id, outcome, index, site, status, data and writes. outcome is Return, Fail or Unsupported. index is zero-based failing instruction index or null. site is the first symbolic failure below or null. status is the integer client status where specified, otherwise null. data is final S data in lowercase hex. writes lists successful provisional field writes in order, including before rollback, each [instruction index, field name, old decimal string, new decimal string]. These are model observations, not runtime logs. No return bytes. For Unsupported use initial data, empty writes and null index, site and status.

## Profile M • main-counter

Name main-counter. Model only the [pinned source template](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rb/templates/counter.root) with default noncompact errors. No new header. The only allowed single role is S. For this profile a one-element role list naming a different key is outside the fixture domain. Tests with an incorrect count are admissible. Validate in exactly this order:

| Check | Failure site | Status |
| --- | --- | ---: |
| One role | Roles.Count | 1 |
| S signer | State.Signer | 3 |
| S writable | State.Write | 4 |
| S data exactly 8 bytes | State.Length | 6 |
| Instruction data exactly 8 bytes | Args.Length | 8 |
| S.owner = P | State.Owner | 9 |
| Little-endian amount > 0 | Body.Zero | 13 |
| u64(value) + amount fits | Body.Add | 11 |

Decode value at offset 0 and amount at offset 0. On success write value and return status 0. Single-instruction expectations are derived from source and published fixtures. Multi-instruction rollback is a model assumption. No emitted program was run in this review.

## Profile Q • native-quota

Name native-quota. A new fixture with separate authority, not a migration of M. Header constants are test-only. S has discriminator 51554f5441303031, version 0100, authority key (32 bytes), available and used (two little-endian u64) at offsets 42 and 50. Total 58 bytes. Instruction is 434f4e53554d4531 followed by one little-endian u64. Native client status is null for success and failure. Use symbolic sites only.

Ordered checks, stopping at the first false condition:

1. At least eight instruction bytes (Dispatch.Short), correct tag (Dispatch.Unknown), exactly 16 bytes (Args.Length).
2. Two positions (Roles.Count). The first must be S by the fixture domain. If the second equals S, reject Alias under this manifest's no-reuse rule. Otherwise it is A or B.
3. S writable (State.Write), owner P (State.Owner), length at least 8 (State.Short), discriminator (State.Tag), length at least 10 (State.VersionShort), version 1 (State.Version), length exactly 58 (State.Length).
4. Actor has signer privilege (Actor.Signer). Authority bytes equal the actor key (Relation.Authority).
5. Amount positive (Body.Zero). Subtract from available or fail Body.Debit. Record the available write immediately in working state. Add to used or fail Body.Credit. Record the used write. Return unit.

## Evaluation algorithm

Use fresh state for each case. Keep immutable starting bytes B and working bytes W := copy(B). Execute tx items in order against W. Never precompute later guards before earlier writes. On Fail stop immediately and emit data B plus the whole provisional write sequence. On complete success emit W, null index and site, and the profile's success status. A successful instruction must be visible to the next one. No state crosses case boundaries.

Values carry explicit unsigned width. Evaluate in mathematical integers and check range before committing an operation. Do not pass u64 through a floating-point number. Emit decimal strings without leading zeros except "0". Preserve every byte outside the field range. These two manifests use straight-line checked updates only. General control flow, arrays, host reads, account creation, typed returns, PDA and CPI are outside R0 despite having design rules in N0 or the decision register. Do not silently discard unsupported operations.

## Exit conditions

1. Reconstruct the four main counter expectations without using the compiler for expected values. Compare the two-role profile independently. Do not aggregate them as one compatibility score.
2. Require exact fixture matches including provisional writes. Refuse malformed fixtures such as duplicate keys, odd hex or signer keys outside roles.
3. Mutate the evaluator separately: swap Q's debit and credit checks, remove authority binding, commit a partial write, restore the last instruction's input instead of B, or add a header to M. Identify a failing case for each mutation. Run a held-out corpus supplied independently.
4. Compare M on actual main output and a pinned local bank before reporting interoperability. Replay Q only after a distinct implementation exists. Document divergences before adding other programs.

A two-manifest pass is a test of the evaluator, not validation of N0 as a language. If the evaluator becomes a list of program-specific branches instead of generic operations, stop and review its design.
