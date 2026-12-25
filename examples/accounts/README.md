# Two account contracts

## Expected behavior

1. A fresh keypair record can be initialized once. Both record and beneficiary
   sign. Only that beneficiary can recover the entire deposit on close.
   The address may be created again with a fresh transaction. The next
   incarnation starts empty and may choose a different beneficiary.
2. A separate counter starts with a controller. The controller can grant
   one delegate permission to increment it, or revoke the grant. A delegate
   cannot grant, revoke or increment after revocation. Rejection preserves state.
3. Each instruction requires distinct keys, even for two read-only roles. Read-only roles need no write privilege.

## Desired expression

Keep signatures specific to the operation. Closing requires record consent,
while incrementing should need only the delegate. The refund destination
belongs to the instance. A read-only candidate supplies a public key without
granting it write access. The runtime account list and language references
are different layers.

## Implementation and limits

[Deposit](deposit.root) uses action 0 to bind the beneficiary and 1 to close.
The test creates a 33-byte zeroed account via a separate system instruction.
The record and beneficiary sign both actions. A separate payer funds the
record and fees. Closure refunds the beneficiary by policy. Reusing a public
key does not preserve identity across lifetimes. Clients needing persistent
identity would need an independent generation or registry. Same-transaction
recreation and PDA closure are outside this contract.

[Grant](grant.root) starts with a pre-provisioned counter. Action 0 replaces
the candidate, 1 disables the grant and 2 increments. Revocation leaves the
stored key inactive. The read-only candidate slot is unused for actions 1
and 2 but must still be distinct. This is a cost of a fixed account list.
The example assumes the controller chooses an eligible, distinct delegate.
There is no claim that every supplied key can sign.

The current close primitive requires the record to sign. Declaring that
signature globally for a combined program would also require it on delegate
operations. Evaluate per-instruction roles before adding new syntax.
Duplicate read/read and write/read roles both return error 2 here. This is
a runtime policy, not a general static borrow checker.

[Tests](../../tests/test_account_lifecycle.py) use signed local LiteSVM
transactions with both compiler modes. [Rust](policy.rs) independently
models the grant policy for a fixed candidate and small counts. It supplies
expected status and state for eleven requests. It is a host model, not a
second deployed Solana implementation. It does not model fees, overflow,
account validation or the deposit lifecycle.

With Python 3.13, solders 0.29.0 and rustc on PATH, run from the repo root

```sh
python -m unittest discover -s tests -p test_account_lifecycle.py -v
```

All three tests must execute. The next comparison should include multiple
candidate keys and an independently authored lifecycle model.
