# 01 • Authority-controlled counter

**Review 03.** This authorization policy differs from the [main template](../reference/baseline.md). It requires explicit migration.

[Shared rules](README.md). Scope: monotone counter with immutable authority. No reset, transfer of control or close. Useful as a minimal client compatibility test.

State: Counter { authority: Pubkey, value: u64 }. Invariant: value equals the sum of accepted increments since creation. No instruction may change authority.

## Handlers

**Create(id)** uses Fresh with domain counter and creator as authority. Set value to zero. A repeat creation fails AlreadyInitialized. There is no overwrite mode.

**Increment(delta)** roles S W, actor!. Require actor.key equals S.authority or Authority. Require delta > 0 or Zero. Compute checked u64 next = S.value + delta or Range. Assign S.value = next and return next. This can continue until the maximum value, when no positive increment is valid.

**Read()** role S R instead of W. Require a valid Counter layout. Return S.value as little-endian u64. Anyone can read. No signer and no writes. Exposing a return value requires an ABI rule for producer and result bytes.

## Distinguishing cases

| Before | Request | Expected |
| --- | --- | --- |
| 8 | authorized +3 | 11, unchanged authority |
| 8 | valid signature by wrong key, delta 0 | Authority before Zero |
| 8 | missing signer and read-only S | Role(0,writable) before signature |
| max | authorized +1 | Range, unchanged |
| 8 | two increments +3 and +max in one transaction | second fails, final 8 |
| 8 | Read with S read-only | 8 without mutation |

**Challenge.** The previous prototype allowed an unprotected update. Requiring a signer still accepts the wrong principal unless the policy binds it to state. A generic runtime owner check cannot substitute for this relationship. Only the initialized increment body is a clean N0 example. Fresh and return encoding remain separate obligations.
