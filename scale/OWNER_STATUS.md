# Error mapping for literal account owners

A checked owned_by_key(account, literal) validates the owner and aborts if it
does not match. The same owner.<role> mapping that already applies to typed
account owners should cover a literal check on that role. Keep the exact
default InvalidAccountData status when omitted. Selecting an error must
never change acceptance, program state on success or rollback on failure.
The operation is a guard returning one on success. It cannot be used as
a non-aborting comparison.

Before this change, an explicit mapping was ignored and a following
require could never select its else code. The constant comparison aborted
first. Keep the guard in place and select the status when emitting that
comparison. No syntax change. A bundle which already supplied an owner
mapping for that role may now see the configured status on failure.
Review such mappings before adopting this compiler.

Exercise an independent certificate registry. Reject a foreign issuer
after a tentative state write, without committing it. Also check success,
an unrelated mapping, a built-in error and a custom status. In the external
v16 initialization trial, compare the same behavior to the original mint
owner check. No program name, address or error value selects an optimization.

## Observations

All eight certificate cases passed. In a separate application the previous
owner mismatch used InvalidAccountData in five cases. Each now returns
the expected custom error. All other 228 recorded observations still
agree with the reference. This says nothing about untested account sizes.
Run python -B -m unittest discover -s tests -p test_owner_status.py.
