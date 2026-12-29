# Checked account transitions between CPIs

These contracts cover two straight-line CPI transitions inside one Rootbit
instruction. They reuse the existing syntax and the existing constant
callee and signer checks. They do not authorize arbitrary calls after CPI.

## Allocate and initialize

**OnlyIf.** A pinned System CreateAccount must pass a distinct authorized
payer and destination, a constant allocation in 1 through 10,240 bytes,
and the pinned Token-2022 key as owner. The destination has no declared
data layout. The next call uses it as the first writable account of an
approved fixed Token-2022 setup instruction.

**Works.** For sufficient funding and a fresh destination, a successful
System call must leave the declared byte length in the account and in
the caller's account info. Check the complete owner before the next CPI.

**Effect.** The first call allocates and funds the account. Subsequent
calls reload its runtime length. A failed allocation or setup must roll
back application changes. Callers remain responsible for funding policy
and choosing a layout compatible with the requested extension.

## Close a token account and retire its authority

**OnlyIf.** Require a classic SPL token account with a live zero balance,
the same writable recipient in both operations and a distinct writable
program-owned local PDA as the closing signer. Require a successful
CloseAccount before the terminal close_pda. Check zero lamports and both
lengths of the closed account before the first direct retirement write.

**Works.** The classic SPL program must accept the closure under its
authority and account rules. Both operations must fit the compute limit.

**Effect.** The recipient receives the rents of both accounts. Failure must
leave balances and data unchanged apart from fees. A program still has
to specify its own economic authorization and withdrawal policy.

## Evidence and limits

These contracts adapt the Solana examples experiment at
`dc3bf6db3c05cfd9289f6a473dc7ef08bedbfc28`.
The implementation in [token_setup.py](../rb/token_setup.py) checks the
account header and the C ABI mirror while the invocation frame is live.
Both new sequences reject aliases, optional tails, loops and branches.
Existing fixed-layout setup also includes the GroupPointer initialization
layout. No new option is needed to write these previously unsupported
sequences. [Frame reuse](COMPACT_CPI.md) is separately opt-in.

The [tests](../tests/test_cpi_transitions.py) compare actual signed
transactions on unoptimized, ordinary and compact builds. They check
commit and rollback, fees, the first error and inner calls. A duplicate
mint initialization must fail after a successful allocation and setup.
A partial token transfer must fail before closure. A mismatched closing
authority must fail inside SPL after the transfer. Tests assume the pinned
System and token programs, adequate compute and fixed account layouts.
They do not verify arbitrary extension hooks, account reuse in later
transactions, or the history of a PDA.

```sh
python -B -m unittest discover -s tests -p test_cpi_transitions.py
```
