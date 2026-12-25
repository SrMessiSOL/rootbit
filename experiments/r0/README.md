# Rootbit R0 • reference evaluation experiment

[Contract](../../docs/rfcs/reference/interpreter.md) · [Frozen corpus](../../docs/rfcs/reference/cases.json) · [Main comparison](../../docs/rfcs/reference/baseline.md)

Rootbit is a programming language for Solana. This experiment asks whether an evaluator written independently of its compiler can identify differences in authorization, checked arithmetic and rollback. R0 started with two manually specified operations over byte arrays. [Source replay](SOURCE.md) now evaluates a restricted subset of existing .root source across three programs. It is an off-chain reference model, not a parser for arbitrary Rootbit programs.

## Reproduce

From the root of this branch using Python 3.13, run the model and checks with the standard library.

```sh
python experiments/r0/r0.py docs/rfcs/reference/cases.json
python experiments/r0/check.py docs/rfcs/reference/cases.json
```

For the differential replay, use a fresh virtual environment with solders 0.29.0. No RPC or funded keys are required. The pinned main commit is an ancestor of this branch.

```sh
python -m pip install solders==0.29.0
git worktree add --detach ../rootbit-r0-baseline 8a33accdb242aab72a2aae4d046e4ac0c8204e70
python experiments/r0/compare.py ../rootbit-r0-baseline docs/rfcs/reference/cases.json
```

Use an unused worktree path. A shallow checkout must have the pinned commit available. The adapter checks the 23 [source file digests](sources.json) after UTF-8 decoding and newline normalization. Only those files are copied into a temporary build directory. The stable compiler emits a default, noncompact ELF. Transactions are locally signed with ephemeral keys. No source files are changed in the supplied checkout.

## Observations

Tested on Windows, Python 3.13, solders 0.29.0. Frozen corpus revision a89560b60f3f34b9132dff70968d7f370404d478. Main revision [8a33accd](https://github.com/SrMessiSOL/rootbit/tree/8a33accdb242aab72a2aae4d046e4ac0c8204e70). Counter ELF: 496 bytes, SHA-256 `7dc7264f664206bc9b661a3a1861290fe3bbd0ef6c345c8420c32c875115faa1`.

| Scope | Observed | Interpretation |
| --- | --- | --- |
| [R0 results](evidence/results.json) | 31/31 expected objects | Two returns, 28 modeled failures and one explicit Unsupported. Only 11 target main. |
| [Main replay](evidence/full.json) | 11/11 matched | One successful counter invocation and ten failing cases. Compare failing top-level index, status and final S bytes. S owner, lamports and other account metadata must stay unchanged. |
| [Additional arithmetic grid](evidence/full.json) | 64/64 matched | Eight starting values by eight increments. 33 successes, 23 overflows and eight zero rejections. A separately expressed upper-bound predicate is checked too. |
| [Negative and mutation tests](evidence/checks.json) | 8 malformed inputs rejected, 5/5 targeted mutations detected | Finite checks of the evaluator. The compiler was not mutated. |

In M11 a provisional 41 → 42 update precedes a second instruction failing with code 11 at index 1. LiteSVM returned final value 41. The provisional write is model evidence only. The adapter does not claim to observe internal sites, writes, payer fees or logs. It rejects changing role privileges across instructions rather than conflating per-instruction declarations with the effective privileges of a transaction.

The 19 native-quota cases bind a separate signer to stored authority. Main's counter requires the state itself to sign. Comparing the two directly would change the policy. U01 checks that unsupported evaluation is reported explicitly. None of these twenty cases contributes to the main agreement count.

## What the result challenges

- Both R0 and its expectations derive from the same review. The evaluator never consumes expect or id for semantics, but independent code does not imply independent assumptions. The grid was chosen by the same author. It is not an external holdout.
- The corpus favors rejection. Q05 is the sole witness for the removed authority predicate. The next reviewer should supply an unseen case with different authority and simultaneous failures, recorded before running the evaluator.
- Reproducing the counter does not show that a new language, binary format or compiler is needed. The main compiler already implements this workflow. The evidence does not compare general source parsing, CPI, PDA, arbitrary accounts or all target instructions.
- The R0 manifests name specific fields, validators and operations. Adding another hand-written manifest per application risks duplicating the product. Do not broaden the VM based on this result.

**Original decision gate (see [follow-up](SOURCE.md)).** Keep the fixtures, differential adapter and existing compiler. Obtain a genuinely independent counter case, then try one existing [portfolio](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/examples/v24/portfolio.root) behavior involving indexed writes and named errors. Require reuse of existing primitives or a general new operation. Stop expanding R0 if it becomes a collection of special cases or cannot reveal a disagreement missed by the existing tests.
