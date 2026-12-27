# Private arithmetic spill lifetimes

## Contract

An expression such as `let mass = units * weight + correction` should keep
the same checked arithmetic and error order when its result is used with
a second input. Reading a serialized input or an account field should
not by itself keep a dead stack temporary alive. This applies equally to
the word operations emitted by 128-bit and 256-bit expressions. Preserve
the original order of arithmetic, guards, calls and account effects.

A direct frame access may observe a spill. So may a load through an
unknown address, an unsupported instruction or a syscall. A register is
an input pointer only when the emitted code establishes that fact on
every path reaching its use. An operation that changes the register or
an alias of its saved value must end the proof. Leave protected dynamic
write intervals intact and retain the existing code if analysis fails.

For a two-word divisor `(high, low)`, a positive minimum of either word
proves a nonzero divisor. Require both operands to be total under the
current facts. Preserve guards for unknown values and zero divisors.
Neither a successful earlier call nor a previous loop iteration grants
that fact to a later use.

When an unsigned carry branch tests `x > room` and a dominating immutable
binding established `room = MAX - y`, the fallthrough after that test
makes `x + y` exact. The strict edge proves that `x - room - 1` is exact.
Require the same immutable names on the same branch and preserve the
final carry check. A comparison against arbitrary headroom, a mutable
value, or an equality alone cannot justify the decrement.

Check a weighted inventory and a separate wide conversion with signed
successes and late errors, compare the full account and fee receipts
and record ELF bytes and CU. Include a branch with conflicting addresses,
an indirect frame observer and a terminal log using five registers.
Compare the paired arithmetic replay against the previous compiler.

## Evidence and boundaries

Previously all indirect loads were considered potential reads of every
frame word. Even a guarded input load could keep earlier scalar stores
alive. A first version abandoned a handler on any backedge. That missed
independent straight-line cases in handlers containing a loop. The final
pass forgets pointer facts at each backedge target and merges only equal
offsets at other joins. Starting with the Solana input pointer in r1,
it follows register copies, nonnegative immediate additions and exact
aligned frame saves. Only accesses wholly within the input address
region qualify. Every call or unknown instruction discards all facts,
and an unclassified store discards saved pointer facts. An address proof
here establishes disjointness from the frame, not valid account bounds.

Fresh liveness still treats calls as observers of every register and
frame word. No change is allowed within a protected write span. For
`left + word * scale`, when the right operand uses a load and a single
immediate instruction, the compiler may compute it in its final register
without displacing the left. The proof requires two different dead
spill slots, distinct registers and a single entry. This preserves the
order of the two calculations and their original checked addition.

Run `python -B -m unittest discover -s tests -p test_checked_spills.py`.
The signed LiteSVM measurements below use typed ranges, compact math
and register allocation before and after the change. The baseline is
PR #86 at `a246571`. The tests also exercise unoptimized controls.

| Example | Previous bytes | New bytes | Previous CU | New CU |
|---|---:|---:|---:|---:|
| Inventory with 10, 20 and 30 units | 800 | 704 | 63 | 51 |
| u128 addition of 2^64 - 1 and 1 | 896 | 872 | 74 | 71 |
| u256 addition of 2^64 - 1 and 1 | 1,840 | 1,728 | 131 | 121 |
| u256 subtraction of 1 from 2^64 - 1 | 2,120 | 2,008 | 173 | 163 |
| u128 conversion of 2^99 divided by 3 | 1,280 | 1,248 | 103 | 101 |

These observations do not imply a uniform improvement for all inputs.
The new carry rule applies to the existing limb operations. It does
not replace the wide multiplication or division algorithms. The last
carry and the original overflow rejection remain observable. The paired
financial replay is separate from these signed cases.

## Paired financial replay

Across 140,000 successful inputs from the [arithmetic suite](matrix/EQUIVALENCE.md),
the checked ELF fell from 13,768 to 12,736 bytes. Mean CU fell from
285.105 to 275.708, median from 188 to 156 and maximum from 3,574 to
3,504. The p95 stayed at 545. The four families below still cost more
on average than the archived Rust control.

| Mean CU | PR #86 | Candidate | Rust archive |
|---|---:|---:|---:|
| Rent transition | 103.139 | 97.139 | 93.033 |
| Compute budget | 119.716 | 113.064 | 104.881 |
| Leader priority | 186.000 | 146.000 | 125.000 |
| Block admission | 94.816 | 92.816 | 89.915 |

Against archived Rust, 100,562 cases cost fewer CU, 400 tied and 39,038
cost more. The checked build still trails the dedicated Crust backend on
all 140,000 cases. See the peer job for freshly compiled controls. These
inputs exercise arithmetic and exclude account provisioning and CPIs.

## Decision at the sharing boundary

Before combining local spill removal with outlining, require that sharing
still saves space and that no measured execution path becomes slower.
The first combined run increased the frozen multi-handler ELF by 4,880
bytes and made 27 paths more expensive by up to 34 CU even though
aggregate CU fell. A shorter sequence can change the match boundaries
and which paths acquire a call. A local proof of deadness cannot predict
that cost. Keep the existing allocation when the caller explicitly asks
for outlining. Standalone entries and bundles compiled without outlining
may still use the new pass. Revisit this restriction once the linker can
price both choices across complete handlers.
