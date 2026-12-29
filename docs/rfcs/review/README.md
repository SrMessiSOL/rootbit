# Design review 01 • where two conforming implementations could disagree

Review target: [the seven drafts at 6a8b2ed](https://github.com/SrMessiSOL/rootbit/tree/6a8b2edb0deb4ec9f7825f6f0bb20c0040f576df/docs/rfcs). This is a first-party design review. It neither changes the language nor records independent approval. The reviewed drafts stay intact. Proposed resolutions below supersede nothing until accepted.

**Finding.** The drafts motivate a language, but cannot yet serve as an implementation contract. Three decisions determine whether the rest can be tested: the observation boundary, account identity over time, and an independent semantics for the intermediate representation. Binary interchange can wait.

| RFC | Recommendation | Decision required before acceptance |
| --- | --- | --- |
| [0001](scope.md#0001) | Narrow | Define an experiment that could favor an Anchor library |
| [0002](execution.md) | Revise first | Distinguish handler, invocation and transaction outcomes |
| [0003](types.md) | Revise | Separate byte layout, logical type, backing identity and lifetime |
| [0004](scope.md#0004) | Revise | Specify authorization evidence and privilege forwarding |
| [0005](ir.md) | Split | Specify typed transitions separately from their encoding |
| [0006](scope.md#0006) | Revise | Define equivalence profiles and independent evidence |
| [0007](scope.md#0007) | Keep alternatives open | Show when a declarative guard changes behavior |

[Reproducible countermodels](models.md) distinguish competing rules with small finite examples. They do not execute Rootbit, Anchor or Solana.

## Suggested order of decisions

1. Agree on the observable outcome and error precedence in [execution](execution.md). Without them, the term equivalent has no testable meaning.
2. Approve account identity and view invalidation in [types](types.md), then specify authority and delegation. Resolve the conflict between per-role checks and cross-role PDA inputs before settling syntax.
3. Hand-evaluate the [IR examples](ir.md) with an independent reviewer. If the same trace cannot be expressed without machine instructions, revise the model.
4. Compare source alternatives and the library baseline. Require a recorded dissent and resolution for any disputed trace. Only then decide what to implement.

No RFC is accepted by this review. No release or benchmark conclusion follows.
