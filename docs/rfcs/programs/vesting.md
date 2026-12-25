# 02 • Irrevocable linear token vesting

[Shared rules](README.md). One grant, one beneficiary, one mint. No revocation or resale. Start and end are slots. Accrual begins at start, with a release cliff that unlocks accrued units.

State: Grant { beneficiary, mint, vault: Pubkey each, total, claimed, start, cliff, end: u64 }. Derived phase is complete iff claimed = total. The issuer has no withdrawal privilege after creation.

## Handlers

**Create(id, beneficiary, total, start, cliff, end)** uses Fresh with domain grant and issuer as creator, issuer source W and vault W. Require total > 0, Now ≤ start ≤ cliff ≤ end and start < end. Validate the mint and fresh vault. Move total from issuer to vault. Store the schedule and claimed = 0 only in the successful transition. A failed deposit leaves no grant.

**Claim(n)** roles S W, actor!, vault W, destination W, Authority(S) R. Bind actor to beneficiary, vault to recorded address, destination to beneficiary and both token accounts to the stored mint. Read t = Now. Reject Complete, then Zero, then Locked if t < cliff. Compute:

```text
vested(t) = 0                                      if t < cliff
          = total                                  if t >= end
          = floor(u128(total) * (t-start)/(end-start)) otherwise
available = checked_sub(vested(t), claimed)
```

Explicitly widen both operands before multiplication and narrow the quotient after checking. Reject n > available as NotVested. Require vault balance ≥ total − claimed. Move n to destination with Authority(S). Revalidate the backing condition against claimed + n. Set claimed = claimed + n. Once complete every further claim fails. Surplus never increases entitlement.

## Distinguishing cases

Grant 10 over slots 100–106, cliff 102. A correct actor at 101 is Locked. A different signed actor at 101 fails Authority. At 102 exactly 3 are available. Claim 2, then 1, then reject 1 at the same slot. At 105 exactly 5 more are available. At 106 the remaining 2 unlock. Total released is 10. If cliff equals end, the release is all at once. A failed transfer leaves claimed unchanged.

**Challenge.** Rounding each elapsed interval independently loses units. Compute cumulative entitlement first and subtract actual claims. A transaction argument claiming to contain time is not evidence of time. N0 needs a typed environment read, explicit call authorization and an independently specified token adapter. If a later slot observation would imply vested < claimed, reject instead of silently resetting claimed.
