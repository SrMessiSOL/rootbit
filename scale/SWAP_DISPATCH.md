# One swap selector with two account lists

Use the constant-product arithmetic from the historical SPL Token Swap
adapter in scale/swap.root as an independent application. The short form
updates a signed pool. The longer form must also record actual input and
output in a writable, owned receipt. An invalid receipt must never fall
back to the short form. Reject malformed wire data before role checks.
A failure after updating the pool must roll back both records. Each
success must match integer arithmetic and preserve or increase x times y.
Check a tight CU budget separately from a sufficient one.

Express the choice with fixed account declarations and the existing
decode_first and allow_extra_accounts dispatch options. Check with and
without outlining. No protocol-specific compiler branch. This experiment
tests a packed curve adapter with an extra receipt, not a deployed program.

## Observations

The signed test ran 96 calls across four input sets, two outlining modes
and twelve scenarios. The 24 successful swaps matched the independent
integer model. All 72 failed transactions preserved every input account.
These include the late receipt rejection, a 500 CU budget, foreign ownership,
malformed messages, signer requirements and account count. The 96 calls
exercise the adapter only. They do not establish SPL Token Swap ABI parity.
Run python -B -m unittest discover -s tests -p test_swap_dispatch.py.
