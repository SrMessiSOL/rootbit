# 04 • Two-of-three governance of a shared limit

[Shared rules](README.md). A fixed council may change a u64 spending limit. This is governance of one state variable. No treasury withdrawal, arbitrary execution, member rotation or concurrent proposals. A single fixed policy isolates the semantics of approvals without requiring dynamic dispatch.

State: Council { members: [Pubkey;3], limit: u64, sequence: u64, pending: bool, proposed: u64, expiry: u64, yes: [bool;3] }. Canonical idle representation has pending=false, proposed=expiry=0 and all yes=false. Every transition preserves three distinct members in the same order. Only Execute can change an existing limit.

## Handlers

**Create(id,limit)** uses Fresh with domain council and first member as creator. Second and third members must also sign. Check all keys pairwise distinct. Store members, limit and sequence=0, idle. The creator is counted once even if also payer.

**Propose(value,expiry)** roles S W, actor!. Require membership. Reject if pending, then if expiry ≤ Now, then if value equals limit. Increment sequence with checked arithmetic. Store pending=true, proposed=value and expiry with all bits clear. Proposing grants no vote. Return sequence. At maximum sequence, no new proposal can start.

**Approve(sequence,value,expiry)** roles S W, actor!. Derive member index by three explicit key comparisons. Reject nonmember. Require pending, exact sequence and exact proposed value and expiry, then Now < expiry. Reject an already set bit. Set only yes[index]. A subsequent approval in another transaction relies on the stored bit, never on the first signer's privilege being available again.

**Execute(sequence,value,expiry)** role S W. Permissionless. Check the same pending identity and time conditions. Require (yes[0] and yes[1]) or (yes[0] and yes[2]) or (yes[1] and yes[2]). Copy proposed to limit and clear to canonical idle without changing sequence. No external call.

**Expire(sequence)** role S W. Permissionless. Require pending, matching sequence and Now ≥ expiry. Clear to idle without changing limit or sequence. A proposal can block progress until expiry. Losing two keys stops future approvals. This design supplies no recovery override.

## Distinguishing cases

A proposes 90 with sequence 1. A approves, then A approves again in a separate transaction. Reject the second and retain exactly one vote. B approves. Any caller can execute before expiry. A replay after execution fails because pending=false. A new proposal with the same value after a later limit change still gets a new sequence. An approval naming the old sequence cannot affect it. At expiry, execution fails even with quorum and Expire succeeds. Two duplicate approvals in one transaction revert both writes.

**Challenge.** A fixed threshold needs neither loops nor dynamic arrays. Constant indices and three branches suffice if typed indexing is specified. A more serious problem is who controls each key. Different keys do not prove different humans, and forwarded signers need not be outer transaction signers. The contract intentionally accepts effective privilege. If outer identity is required, this profile is insufficient. The approval must bind to the state instance, sequence and complete immutable action. The address selects the council instance. The bit's meaning depends on fixed membership.
