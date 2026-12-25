# Typed action experiment

## Contract and decision

Specify observable behavior first, choose how to express it, then check the
implementation. An instruction either commits its ordered writes or fails
with no changes to the program records. Transaction fees are outside that
claim. A write role permits reading too. Signer presence and application
identity are separate predicates. The first failing statement wins after
routing and account validation.

Use one immutable Operation per action for the experimental ABI and native
body. resolve() consumes packed field declarations and a restricted expression
syntax. It binds names, widths, offsets, permissions, guards and checked stores.
The ABI exposes record-relative offsets. The backend currently knows about
the 88-byte loader header, as does resolution. Moving physical addresses out
of semantic fields is necessary before supporting other layouts.

No executable body is reparsed by the backend. The existing loader still
needs a synthetic Program envelope for count, ownership, permissions and
lengths. The earlier adapter remains a regression baseline. Neither that
adapter nor the public compiler has migrated to this IR. Keep the public
compiler unchanged pending a decision on this experiment.

## Arithmetic

Packed little-endian i/u8 through i/u128. Operators preserve width and
signedness. Casts such as u8(x) check the destination range. Signed division
truncates toward zero. MIN divided by -1 and its remainder both overflow.
This experiment assigns 11 to overflow and 12 to a zero divisor. The legacy
compiler uses 11 for zero divisors too. Resolve that ABI difference before
migration. Sign and magnitude are internal temporaries only. Wide multiply
and division expand 128 steps inline, so expression count can exhaust
branch range and program budgets. Native means generated sBPF, including
multiword sequences.

## Reproduce

From the repository root with Python, rustc and solders (tested with 0.29.0):

    python -m unittest discover -s tests -p test_action_integers.py -v
    python -m unittest discover -s tests -p test_native_actions.py -v
    python -m unittest discover -s tests -p test_actions.py -v

Check for skipped tests. The Rust oracle and LiteSVM consume the same seeded
inputs through a Python reference. The VM checks signed transactions, exact
record bytes and custom failures, including rollback after a store. The cmp
case tests the less-than predicate only. A prior sign extraction bug made
i8(1) fail conversion to u8. Keep that positive case in the corpus.

## Cost and adoption

Local observation with optimized orders, solders 0.29.0 and separate payer.
Both routes reserved three units at price seven. These figures are diagnostic
and are outside the regression gate.

| Metric | 158fbe8 | Typed actions |
| --- | ---: | ---: |
| ELF bytes | 4952 | 8496 |
| Reserve CU | 141 | 252 |
| Approve CU | 130 | 187 |
| Cancel CU | 141 | 229 |
| Deliver CU | 132 | 189 |
| Inspect CU | 52 | 83 |

Do not promote this lowering yet. Measure a width-specific unsigned path
against the same semantics and a second application. Compare equivalent
failures as well as successful state transitions. Avoid special cases for
orders. The current subset has no loops, calls, CPI, variable-length fields
or general Rust translation. The Python AST parser is an experimental input
adapter, not a proposed surface-language dependency.
