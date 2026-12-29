# Explicit public retirement of a fixed record

A rental service can mark a receipt final and let a keeper recycle its
storage. Only the recorded renter receives funds. The renter can be
offline. Today the existing three-argument `close` correctly rejects
a destination without a signature. Keep that rule in every existing
program. Make public initiation visible at the actual effect.

~~~text
account receipt mut owned active:u8 serial:u64 refund:pubkey
account renter mut
require receipt.active == 0 else 61
close(receipt, renter, public_refund(receipt.refund))
accept
~~~

`public_refund` is a policy marker for this argument only. It has one
direct public key field of the source. No instruction key, other record,
computed address or implicit fallback is accepted. Keep all declared
role constraints including any explicit signer. Check the policy in both
typed analysis and physical lowering. Use the existing terminal local
effect and independently recover its policy in the linked checker.

The developer must validate the type and eligibility to retire, every
outstanding obligation and the origin of the stored destination. The
marker explicitly allows an arbitrary caller. It cannot establish that a
record is final. A missing guard in the application can allow premature
closure. The compiler excludes earlier writes, CPI and variable source
layouts. The linked proof assumes validated, disjoint accounts, valid
bases, a correct zero-fill syscall and enough compute. It establishes
the key comparison, checked credit and exact clear ranges at this site.
See [close effects](CLOSE_EFFECTS.md) for the local contract.

Exercise unsigned and signed beneficiaries, a different key in each
word, overflow, unchanged state on a late failure and an independent
market model. Keep the policy separate from the pinned comparison.
