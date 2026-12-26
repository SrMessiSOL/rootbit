# Exact instruction layouts in one program

## Contract

A repair shop accepts two work reports with the same selector and the same
technician and shop accounts. One uses a compact count. The other uses a
wide count and optionally validates a receipt. Routing must pick the exact
declared message length first and the account count second. An unknown
length must fail with the instruction error even if accounts are missing.
A known length with no valid account count must fail with the account error.
A failed signature, receipt or post-write check must roll back. Never retry
another handler after selecting one.

Use ordinary checked declarations such as `input tag:u8 count:u8` and
`input tag:u8 count:u64`. Only the link recipe opts in.

~~~python
bundle([(11, compact), (11, wide), (11, receipt)],
       decode_first=True, wire_variants=True)
~~~

The original decoder rejects mixed widths. Dispatching only on account
count cannot distinguish these two reports. A second tag would change the
wire contract. Keep the old default and its output for existing programs.
Require exact input sizes, a one-byte selector and fixed account declarations.
Reject duplicate selector, size and account-count combinations. With
`allow_extra_accounts=True` the largest matching declared prefix wins
within the selected width. Otherwise require exact account count.

This selects fixed layouts. Handlers must validate any internal lengths,
counts, flags and contents. Truncation to a different valid layout is
indistinguishable from an intentional message of that length. The linker
does not infer a schema, change the signed branch range or prove global
behavior. The shop tests exercise the runtime contract and the independent
irrigation tests locate dynamic writes in the resulting executable.

## Checking elapsed seconds

One layout can carry a publication time in seconds. A slot alone cannot
establish elapsed seconds. A depot must stamp its receipt with the signed
Unix time from the same Solana Clock read as the slot, including pre-epoch
values. An unrelated hint in the message must have no effect. Make this
an entry-only checked expression, `let received:i64 = clock_unix_timestamp()`.
Reject parameters and implicit unsigned reinterpretation. As with
`clock_slot()`, a failed sysvar read fails the instruction.
The runtime supplies this time. No proof of time accuracy or monotonicity
is implied.

The first implementation treated the raw clock word as a magnitude.
The negative-time receipt comparison failed. Using the normal signed
field decoder preserves both the sign and the magnitude. The regression
checks both signed endpoints with and without reading a slot, including
the number of Clock calls in the emitted image.

## Distinct accounts

A repeated account can have a role-specific rejection. A receipt handler
may report a duplicate shop and technician differently from other accidental
duplicates. A global override changes unrelated handlers. In decode-first
recipes use `errors={"alias.shop.tech": 71}` for an unexpected reference
from shop to the earlier technician. Preserve the default alias error for
all other pairs. The mapping applies wherever these role names occur in
that order. It never permits an alias, changes an explicit alias declaration
or reorders previously evaluated constraints. Refuse unused role pairs.
