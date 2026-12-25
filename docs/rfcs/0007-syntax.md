# RFC 0007 • Human-readable source and review

Draft for review. Depends on 0001–0006. All snippets below are sketches, outside the current parser.

## A. Explicit checks

```rust
account Quota {
    authority: Pubkey,
    available: u64,
    used: u64,
}

pub fn consume(q: &mut Quota, actor: Signer, n: u64) {
    require(q.authority == actor.key, Unauthorized);
    require(n > 0, BadAmount);
    q.available -= n;
    q.used += n;
}
```

The reader sees failure order. Repeating an authorization guard in several handlers risks omission. Here Signer requires effective signer privilege. An account value carries no implicit business authorization.

## B. Declarative relationships

```rust
pub fn consume(q: &mut Quota, actor: Signer, n: u64)
    where q.authority == actor.key else Unauthorized
{
    require(n > 0, BadAmount);
    q.available -= n;
    q.used += n;
}
```

Both forms intend the same result for this example. The second moves authorization into the public signature. It is equivalent only when the check precedes user statements and retains the same error. A formatter must never reorder checks.

## Extend the comparison

For vesting, give both readers a trusted clock input and require authorization before checking the unlock time. For escrow, require a named transfer target, declared writable accounts and a scoped PDA signer. Avoid shorthand that silently infers a signer from an account name.

```text
vesting A   require(plan.authority == actor.key, Unauthorized);
vesting B   where plan.authority == actor.key else Unauthorized
both        require(clock.slot >= plan.unlock_slot, Locked);

escrow A    require(deal.beneficiary == recipient.key, WrongRecipient);
escrow B    where deal.beneficiary == recipient.key else WrongRecipient
both        invoke token.transfer(vault, recipient, amount)
                signed_by vault_authority
                writable(vault, recipient);
```

These fragments omit validation of token layout, mint, program address and PDA derivation. They are review prompts. They cannot authorize a real transfer.

## Proposed decision and experiment

Start with explicit checks and typed account roles. Keep instruction and account encodings in an inspectable ABI description. Retain familiar field access and function notation. Do not require Rust lifetimes or macros for ordinary handlers.

Give both versions in alternating order to independent Solana developers. Ask them to identify all writable accounts, add a second authority, predict simultaneous failures and explain which balance is stale after a call. Record errors, completion time and explanations. Compare against Anchor. Adopt declarative relationships only if reviewers miss fewer checks without new ordering mistakes.

Diagnostics should point to the conflicting source spans, identify the affected account and suggest a valid action. Example: an outstanding view of vault crosses a writable CPI. End the borrow and decode vault again before reading its balance.

Open question: should an exported handler declare every potential CPI explicitly or should tools infer them and require confirmation during review?

## Five-program review • proposed clarification

Reviewers should be able to recover from source alone which time boundary is inclusive, whose signer privilege is passed to each leg of [escrow](programs/escrow.md), and whether a [market](programs/amm.md) quote rounds before or after multiplying. If a proposed shorthand hides any of those answers, retain the explicit form. The program designs specify behavior without choosing final syntax.

## Review 03 • reference interpreter boundary

The first evaluator needs no syntax change. Retain the existing portfolio workflow as a control. See the [decision register](reference/decisions.md), [R0 contract](reference/interpreter.md) and [main comparison](reference/baseline.md).
