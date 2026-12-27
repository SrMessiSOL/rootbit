# Checked native calls with two-word parameters

## Expected behavior

A checked native u128 or i128 function can use a one-word implementation
only when every call supplies nonnegative word-sized arguments and all
intermediate results fit the same interval. Arithmetic must remain exact,
with each original argument evaluated in source order. For example,
`native fn units(q:u128, m:u128) -> u128 = q * m + 2` may operate on one
word when the callers restrict both inputs to bytes. Accepting a full
u128 at any site can require the original two-word multiplication.

The signed case uses the same proof only for nonnegative inputs and
intermediate results, where division and remainder agree with unsigned
arithmetic. Preserve the full checked path for negative values, a
possible zero divisor, any intermediate outside that range, or a missing
proof. The two-word ABI, error ordering and transaction rollback stay
unchanged. The feature requires the experimental typed range policy.

Exercise independent inventory and signed time calculations, mixed and
nested callers, both call orders, mutable inputs, late rejection, high
limbs, signed endpoints, overflow and zero divisors. Check successful
results and the first error against explicit expectations and compare
the complete transaction receipt with the existing compiler.

## Proof boundary

The incoming high word must be exactly zero for every argument. Derive
low-word intervals from immutable values on the current path. Join all
emitted callers by the interval hull of each parameter, treating any
unproved tuple as unknown. Caller-before-callee emission completes the
join before selecting an implementation. Isolated frames use only their
own parameter names and slot mappings. Calls in a wide function pass
the bounds of their source expressions to their children in evaluation
order. Unsupported expressions contribute no proof.

For a leaf with up to 32 binary operators, the checked scalar analysis
must prove every operation total under the merged intervals. Only then
can the shared implementation use one-word arithmetic and return zero
as the high word. Check the same property separately at each call site
before removing its status branch. All original arguments are evaluated,
including those ignored by the function. Wide results still return in
r2 and r3, with status in r0. The optimization does not attach persistent
facts to mutable return slots or assume that a small quotient implies a
small product. More general signed intervals and wide result propagation
remain future work.

## Targeted evidence

[The transaction tests](../tests/test_wide_native_facts.py) replay the
same signed inputs under both policies, with compact arithmetic and
register allocation enabled. The examples below use 123 and 12 as
input words. The nested example adds a second native function calling
the inventory calculation on an incremented first parameter.

| Program | Control bytes | Ranges bytes | Control CU | Ranges CU |
|---|---:|---:|---:|---:|
| Unsigned inventory | 2,416 | 944 | 217 | 83 |
| Signed duration | 5,168 | 1,848 | 307 | 125 |
| Nested inventory | 3,248 | 1,792 | 279 | 145 |

The measured deltas include other range-driven changes in the caller.
The probes are separate from the 50-program matrix.
