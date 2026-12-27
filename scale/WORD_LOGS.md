# Terminal word logs

## Expected behavior

Two independent applications, a meter and an inventory ledger, should
publish one ordered five-word observation when a checked entry reaches
its final statement. For example, after a successful withdrawal:

```text
stock.units = stock.units - amount
log64(8, before, amount, stock.units, 0)
accept
```

Read current values in source order. Accept unsigned words through u64.
Reject implicit loss of high bits and signed values. A failing guard must
not emit the event. A later instruction failure rolls back the data while
the transaction log still contains earlier events. Consumers must check
transaction status. Compare logs and account data on signed messages,
including a value above 2^63 and a failed second instruction.

The prior compiler has clock and account effects but no five-word log
statement. Limit the first form to a single unconditional terminal event
so a syscall cannot clobber live input pointers. Reject loops, functions,
pre-validation events and whole-program proofs involving this effect.
Existing binaries must keep their original capabilities and bytes.

An event immediately following an unconditional CPI may use only scalar
names and literals. Copy those words to the private frame before the
first adjacent call. The caller loads only immutable frame slots or
constants after a successful return. Reject expressions and field reads
in that position. A failed token transfer must not emit a success event.
The dispatcher may also map an explicit guard to `ArithmeticOverflow`
to distinguish overflow from an application-specific failure.
An explicit funding guard can also map to `AccountNotRentExempt`.
The compiler does not infer either application policy.

An explicit `target.<role>` status must apply to both the key check and
the executable bit of a statically declared callee. Leave duplicate
aliases under the existing callee rule. Reject unused target policies.
Keep the original status when no override is given.

When a protocol accepts a longer payload for one operation, the same
extension must still fail for every exact-width operation. Provide
`trailing_inputs` as an explicit set of checked handler sources under
decode-first dispatch. Require an unambiguous single handler for each
extensible selector. The input prefix must exist in full. Use actual
data length for the program ID position, including in owner checks.
