# RFC 0004 • Accounts, permissions and invocation

Draft for review. Depends on 0002 and 0003.

## Proposed rules

Authority is a relationship between an operation and a principal. The runtime owner of an account is a program identity. A field named owner or authority in the data is an application value. Signer privilege is a fact of this invocation. These three checks are independent.

| Role | Required evidence | What it permits |
| --- | --- | --- |
| Public key | Valid bytes | Comparison only |
| Signer | Effective signer privilege | Satisfy an explicitly named signature requirement |
| Mutable local state | Writable, expected executing owner, valid layout, unique borrow | Direct field writes subject to handler rules |
| External token account | Expected token program and layout, validated mint and relationships | Decoding and explicitly authorized CPI |
| Program target | Executable plus pinned address or declared policy | Invoke within the stated effect ceiling |
| PDA signer | Validated seed schema, bump and derivation under this caller | Scoped signing for a declared call |

A handler accepting any signer must say so explicitly. A handler protecting state must bind a signer to a named authority or document its alternative policy. The type checker cannot infer business entitlement from field names.

### PDA identity

Use domain-separated seed schemas with fixed-width or unambiguously framed variable components. Specify byte order and bump policy. Default new accounts to canonical bumps. Derive expected identities from validated inputs. Recheck stored bumps against the declared policy. Knowing another program's PDA address does not give this program signing power.

### CPI boundary

Declare target, ordered roles, requested signer/writable permissions, argument layout and allowed effects. Delegate the minimum required. Reject privilege expansion except valid caller-derived PDA signer authorization. Preserve the distinction between passing a writable account and writing its data directly. An unmodeled callee can change any forwarded writable state within runtime rules. End affected borrows, revalidate, then check postconditions. A pinned program address alone does not establish stable code or behavior.

For an escrow release, check the vault identity, approved beneficiary, mint and token program. Forward only the necessary transfer roles. Reload balances before asserting a delta. For fee-bearing tokens, require an explicit accounting model or reject that profile. Never silently assume the destination receives the gross amount.

## Tests and unresolved choice

Reject a wrong signer with valid credentials, swapped mint, duplicate writable roles, wrong PDA bump, unexpected executable target and stale state after CPI. Include an intentionally valid read-only alias. Compare strict role separation against a future explicit alias-aware primitive. Decide whether dynamically selected program targets require a separate language profile.

[Host rules](https://solana.com/developers/docs/core/cpi/cpi-execution) · [Anchor constraints](https://www.anchor-lang.com/docs/references/account-constraints)

## Five-program review • proposed clarification

[Council](programs/multisig.md) approval persists as state keyed by instance, proposal sequence and immutable action. The signature privilege itself expires with the invocation. [Escrow](programs/escrow.md) requires two calls with different authorizers. A taker's signature must never be forwarded as the vault signer. Declare payer reuse separately from data borrowing. Treat vault authority as an unimplemented adapter contract until the seed encoding and delegated effects have independent traces. See L05, L08, L09 and L16.

## Review 03 • reference interpreter boundary

State signing and separate signer authorization are different policies. Require explicit migration. See the [decision register](reference/decisions.md), [R0 contract](reference/interpreter.md) and [main comparison](reference/baseline.md).
