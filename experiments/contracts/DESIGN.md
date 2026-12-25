# Expected behavior before implementation

A pre-provisioned shop holds available units, the manager key and a unit price.
A pre-provisioned order holds the buyer key. Both records belong to this
program. There is no payment or asset transfer in this model.

| Operation | Required roles in wire order | Effect |
| --- | --- | --- |
| Reserve | writable shop, writable order, signing buyer | move positive units to an empty order and snapshot total price |
| Approve | read shop, writable order, signing manager | authorize fulfillment for that shop |
| Cancel | writable shop, writable order, signing buyer | return pending units exactly once |
| Deliver | read shop, writable order, signing manager | finalize an approved order |
| Inspect | read order | assert the expected state without writes |

A manager cannot sign for the buyer. Changing shop identity invalidates
approval even if both shops have the same manager. A failed price calculation
must not commit any partial debit. Cancellation and delivery are terminal.
Stock plus pending, approved and delivered units is conserved. Inspect needs
no program signer. A separate payer always signs the transaction.

For integers use checked addition, subtraction, multiplication, negation,
division, remainder and explicit checked conversions. Signed division truncates
toward zero. Remainder follows the dividend. Zero divisors fail. MIN / -1
and MIN % -1 fail for signed types, matching Rust checked operations.
Reject out-of-domain operands before evaluation. No implicit wrapping.

## Representation and implementation

[actions.py](actions.py) defines typed instruction signatures. Each operation has
a unique one-byte tag, an ordered list of account roles, read or write access,
independent signature requirements and fixed-width integer parameters. The
body and record layouts remain trusted Rootbit source. This is not a fully
typed expression IR. Authorization by stored identity is explicit in each
body and is separate from checking signer bits.

The experimental router reads account count and reuses the compiler's
loader parser on anonymous variable-length accounts. On a length mismatch
(code 8), it tries the next declared length for this account count. The
routed fragment validates its tag and all its own accounts again. Entire
linked fragments retain their relative branches. The cost is repeated
parsing and a larger binary. This design depends on the current loader
format, error code and position-independent fragments. It has not been
validated for CPI, helpers with relocations, variable-length vectors or
alternate loader formats. Review those assumptions before adopting it.

[orders.py](orders.py) contains no compiler hooks. Program-specific rules
stay in the example. The test creates a second variant with a different
payload size at the same account count. The router must reject invalid
lengths and unknown tags before executing a transition. Read access is a
minimum capability. Additional transaction-level privileges are allowed.
This application assumes initialized, correctly typed records. It does
not create accounts, move tokens or model partial delivery.

## Reproduce

From the repository root with Python 3.13, solders 0.29.0, Node 24 and
rustc installed, use an empty output directory.

```sh
python -m experiments.contracts.clients /tmp/orders
python -m unittest discover -s tests -p 'test_action*.py' -v
npm install --prefix /tmp/ts-check --ignore-scripts typescript@5.9.3
python -m experiments.contracts.check_clients /tmp/ts-check/node_modules/typescript/bin/tsc
```

The generated ABI describes numeric offsets, names and account access.
JavaScript emits plans and a web3.js instruction constructor. TypeScript
wraps JavaScript with operation-specific argument and account types.
Rust emits independent byte and account-meta builders. The client check
compares five order plans and twenty integer endpoints to explicit
expectations. TypeScript and JavaScript share their runtime. The optional
TypeScript comparison is outside the default regression command.

## Arithmetic evidence

[integers.py](integers.py) is executable host semantics. The test uses
Rust checked operations and TryFrom as an independent oracle for every
source/target type pair, rounding, overflow and zero divisors. The corpus
uses seed 712. The count is a sample, not a proof. There is no new native
signed arithmetic lowering in this change. The order ELF uses existing
checked u64 arithmetic. Other wire integers use explicit little-endian
parts. Never treat a byte roundtrip as evidence of arithmetic equivalence.

## Decision

Keep this separate from the public compiler until independent cases
confirm code size, runtime cost, diagnostics and translation correctness.
For a migration test, compare a previously unseen Rust application with
its emitted instructions and account states. Do not teach the generator
individual program names or translate each instruction by hand.
