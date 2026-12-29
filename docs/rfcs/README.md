# Rootbit language design • request for comments

**Review 03.** [Compare against main](reference/baseline.md) before expanding the design. [18 scope decisions](reference/decisions.md) define the [first reference evaluator](reference/interpreter.md) and [31 fixture expectations](reference/cases.json). These are proposed decisions. No compiler or runtime was executed for this review.

[Read the first critical review](review/README.md) for disputed semantics, proposed alternatives and runnable countermodels. All seven drafts remain open.

**Review 02.** Read the [five complete behavioral designs](programs/README.md), [decision ledger](programs/limitations.md) and [finite checks](programs/calculations.md). They challenge N0 without extending the compiler.

**Revision 2.** Read [execution](0002-execution.md), [types](0003-types.md), [semantic IR](0005-representation.md) and [the worked examples](formal-vectors.md) together. N0 is a deliberately small proposed profile. It takes precedence for these examples over the broader targets in the other drafts. No compiler support is implied.

Seven open proposals for a general-purpose on-chain language for Solana. These are design questions for review. They do not change the released language or the experimental compiler. No example in this directory is a deployment recommendation.

Start with the [comparative study](COMPARISON.md). Then review the proposals in dependency order.

| RFC | Question | Proposed default |
| --- | --- | --- |
| [0001](0001-principles.md) | What should developers be able to express? | Explicit state transitions on supplied accounts |
| [0002](0002-execution.md) | What is an observable result? | Ordered checks, effects and transaction outcomes |
| [0003](0003-types.md) | What does a reference mean? | Typed views scoped to validated backing accounts |
| [0004](0004-authority.md) | Who can act on which account? | Separate identity, authority and delegated privileges |
| [0005](0005-representation.md) | Do we need a binary language? | Defer a public binary, test an internal typed representation |
| [0006](0006-evidence.md) | What can we claim? | Report evidence per property and boundary |
| [0007](0007-syntax.md) | How should developers write this? | Compare explicit and declarative forms before choosing |

**Review procedure.** For each RFC, record a concrete counterexample, the competing rule, its effect on existing clients and the test that would distinguish them. Decisions remain open until maintainers document rationale, unresolved objections and evidence. Changes to accepted semantics require a superseding decision. RFC numbers indicate dependencies, not release priority.

The [existing prototype](https://github.com/SrMessiSOL/rootbit/tree/55a805609e8b06ad3440da7ed793e54f3bdbdf62/experiments) and [earlier migration work](https://github.com/SrMessiSOL/rootbit/pull/60) are evidence, not normative specifications. Keep them unchanged during this review. The next design exercise is to manually trace the same three programs in RFC 0006 using both source styles in RFC 0007. Record ambiguities before implementing a frontend.
