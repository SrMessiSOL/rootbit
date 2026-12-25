# Source replay 01 • incremental decision

Rootbit is a language for writing Solana programs. R0 is a separate offline evaluator that supplies expected behavior for comparison with emitted sBPF. This experiment tests whether one set of source operations can cover an existing program without writing a new manifest for its business logic.

## Reproduce

From this branch's repository root, with Python 3.13 and a full Git history:

```sh
python -m pip install solders==0.29.0
git worktree add --detach ../rootbit-r0-baseline 8a33accdb242aab72a2aae4d046e4ac0c8204e70
python experiments/r0/check.py docs/rfcs/reference/cases.json
python experiments/r0/compare.py ../rootbit-r0-baseline docs/rfcs/reference/cases.json
python experiments/r0/replay_source.py ../rootbit-r0-baseline docs/rfcs/reference/cases.json
```

Reuse the detached directory if already prepared for the [first replay](README.md). The final command prints the report to stdout and compiler messages to stderr. Compare with [the recorded report](evidence/source.json). The adapter validates the 23 normalized snapshot inputs in sources.json, copies the pinned compiler inputs into a temporary directory and builds each source with default errors. There is no RPC. Local signed transactions use ephemeral keys and a separate fee payer.

## Boundary

[The interpreter](source.py) accepts trusted, well-formed single-state examples. It derives packed offsets from declared fields, recognizes checked enums, fixed arrays with dynamic indices, a single mutable owned state with optional signer, unary helper calls, immutable locals, guards with optional error names, checked unsigned arithmetic and sequential writes. Python AST is used for expression syntax. The evaluator walks a restricted set of nodes without evaluating program text as Python. It imports no compiler or target simulator modules. It shares the R0 transaction result and rollback machinery. The legacy manifests remain available for the original corpus.

The [harness](replay_source.py) knows the input layouts to construct independent bytes. Only the harness selects programs and their test data. The interpreter does not branch on program names, fixture IDs, declared field names or test results. The published Portfolio example is compared against its original expected bytes as well as the ELF. Counter also checks the original expectations. Bins is a separately authored variation within this project, not an independent external submission.

This is not a source validator. Unsupported or malformed declarations can raise Python exceptions or differ from main's diagnostics. Do not use it to admit arbitrary source. It does not model multi-account calls, resource limits, loops, arbitrary types or complete client behavior. The source evaluator and main both use Python expression parsing, so parser mistakes can be correlated.

## Observations

| Program | Matched | Success | Rejection | Failed after provisional model writes |
| --- | ---: | ---: | ---: | ---: |
| [Portfolio](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/examples/v24/portfolio.root) | 401/401 | 82 | 319 | 2 |
| [Bins](bins.root) | 129/129 | 21 | 108 | 28 |
| [Counter](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rb/templates/counter.root) | 11/11 | 1 | 10 | 1 |

Compare top-level failing instruction index, numeric code and all state data bytes. Check owner, lamports and other state metadata separately. Only the model reports provisional writes. Errors sharing status 13 do not reveal which check failed inside the ELF. This is agreement on selected observations only. The 11 Counter cases overlap the original corpus.

The published Portfolio case updates slot 2 from 8 to 42 and last to 1. The 401 cases include that fixture, 360 boundary combinations, 32 distinct-element inputs and eight extra scenarios. These exercise named error 200, bounds, enum validity, overflow, permissions, bad lengths, multiple successful instructions and rollback. Bins changes parameter order, array length, field order, enum cardinality, helper math and custom error 231. It writes the enum before touching the indexed amount.

An early grid repeated the same number at every array position. It could miss an incorrect read. We added nonuniform arrays and changed the evaluator's read index to zero in memory while preserving the write index. Every targeted nonzero-index case detected the change (24 Portfolio, 6 Bins). This is one mutation tested on 30 inputs, not 30 distinct mutations. No compiler mutation was made.

The report was reproduced twice on the same Windows environment. The prior 31-case checks and 64 additional Counter grid results were unchanged. The external holdout requested in review 03 remains open.

## Decision

Retain main and its ABI. Stop expanding R0's grammar for now. The first candidate for main is a small regression suite using existing tooling: distinct array elements, a custom error versus out-of-bounds combination, checked overflow and a second-instruction rollback case. Keep the local single-instruction runner separate from transaction-level LiteSVM evidence. Do not merge the stacked experimental branches wholesale.

Before proposing that patch, demonstrate what the existing tests miss, check for duplicate coverage, run from a clean pinned checkout and seek an independently supplied case. If existing coverage already catches the same changes, contribute only missing vectors or documentation. An interpreter that matches three examples does not justify a backend rewrite or a new public syntax.
