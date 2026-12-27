# Numeric reads from different caller frames

## Expected behavior

Two callers can request the same checked computation on an indexed
quantity even when one has an extra charge to apply later. A validation
program can read a packed input array. Both should use ordinary indexed
expressions, preserve the caller's locals and account bases, return the
first error, and commit the same bytes as independent inline programs.
The verifier must account for each caller's actual frame and continuation
before admitting a shared helper. A bad offset, a changed save or a
missing check must invalidate the linked certificate.

The outliner emits a pointer to the caller's frame in r1. Its optional
constant displacement can differ across callers. The original linked
numeric checker accepts only a zero displacement and a register-held
account base. Existing native calls exclude an entry from outlining,
and the default outlined regions contain no calls. A separate opt-in
[nested policy](NESTED_CALLS.md) checks both levels of a shared suffix.

## Linked checks

For each caller, recover the constant adjustment from the final
instructions. Check that the adjustment plus each leaf displacement
equals the original stack offset for that caller. Private stores cannot
overlap a protected ABI pointer. For an indirect base reload require the
exact slot established in the caller's serialized account or instruction
walk. Compare the leaf instructions against the caller's pre-outline
region, including each local branch, failure edge and terminal status.
Check every caller's saves, live output exports, restores and error
propagation. The continuation uses the compiler's liveness model. The
linker recipe, pre-outline instructions and liveness remain trusted inputs.
This is a local check of relocation, bounds and base preservation.

The checker rejects a split access, any call inside the leaf and unknown
prologues. The first experiment with five owner checks used a register
permutation outside the inline checker's ABI model. Keep it unsupported.
The five-account case below uses four read-only records and a fifth
owned destination. No emitter or default optimization choice changed.

## Evidence

Run `PYTHONPATH=tests python -B -m test_shared_calls` with Z3 and
LiteSVM. Both layouts use typed ranges and register allocation. Each row
covers ten signed transactions, including both capacity boundaries,
overflow before a bad index and a late failure after an earlier write.

| Program | Inline bytes | Shared bytes | Inline CU | Shared CU | Largest CU increase |
| --- | ---: | ---: | ---: | ---: | ---: |
| Freight, shifted caller | 3,912 | 2,712 | 2,171 | 2,238 | 13 |
| Schedule, input byte | 3,464 | 2,456 | 1,901 | 1,967 | 11 |
| Freight, fifth account | 4,472 | 3,264 | 2,737 | 2,803 | 11 |

The checker additionally exercises signed adjustments of +16 and -16
bytes, with and without register allocation. Altering the adjustment, an
indirect address, a status, a result spill or a restore must reject the
certificate. All three smaller images cost more on some cases. Keep them
ineligible under the [zero-slowdown policy](LAYOUT_CHOICE.md).
