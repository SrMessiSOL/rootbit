# 03 • Atomic two-mint escrow

[Shared rules](README.md). A maker locks A for a fixed amount of B from a named taker. One fill, no partial fills and no maker cancellation before expiry. Maker and taker must differ.

State: Deal { maker, taker, mintA, mintB, vaultA: Pubkey each, give, want, expiry: u64, status: u8 }. Status values 0=open, 1=filled, 2=refunded. Reject other encodings. The two terminal states have no outgoing transitions.

## Handlers

**Open(id,taker,give,want,expiry)** uses Fresh with domain deal, maker as creator, maker source A W, vault A W, mints A and B R. Require distinct participants and mints, positive quantities and expiry > Now. Move give from maker to vault. Pin the terms and set open. Require vault balance ≥ give while open.

**Fill()** roles S W, actor!, taker source B W, maker destination B W, vault A W, taker destination A W, Authority(S) R. Validate signed taker and all stored identities, mints and recipient authorities. Require open then Now < expiry then backing ≥ give. Move want B from taker to maker. End and refresh affected views. Move give A from vault to taker with the scoped signer. Check both transfers' exact deltas against pre-call snapshots. Set filled only after both succeed. The payment signer is never passed to the vault transfer.

**Refund()** roles S W, actor!, vault A W, maker destination A W, Authority(S) R. Bind maker and vault. Require open then Now ≥ expiry. Move give A back to maker. Set refunded. Any unsolicited excess stays outside this agreement.

## Distinguishing cases

With give=6, want=4 and expiry=50, start from balances (vault A=6, taker A=2, taker B=9, maker B=1). A fill at 49 yields (0,8,5,5). If the second call aborts, all four balances and open status are restored. An attempted payment still distinguishes this trace from entry rejection. At 50 only refund is available. For two fills on the same open deal, a later execution observes the terminal status. If both fills are attempted in one transaction, the second rejection rolls back the first.

**Challenge.** A program can fail after making a visible call. State equivalence does not imply call equivalence. The model assumes an explicitly constrained legacy token callee with no callbacks and excludes arbitrary cross-program reentry. Generalization requires a call-stack policy and a defined result for a callee that changes a relied-on relationship. No source-level catch is assumed.
