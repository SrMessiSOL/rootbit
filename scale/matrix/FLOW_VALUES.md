# Simplifying allocated words

The behavior to preserve is the exact value consumed by each guard and
write. Keep the same account checks, the same first failure, the same
committed bytes or rollback and the same fees. These two opt-in passes
operate on the shared code generator, after the existing register allocation.
Neither changes Rootbit syntax or the default profile.

## What can be removed

A pair of left shifts by 30 and 2 bits on the same word has the same
effect as one shift by 32. Positive powers of two in immediate wrapping
multiplication and unsigned division give the corresponding left and
logical right shifts. Coalesce a run only for totals below 64, without an
alternate entry or protected boundary inside. A 32-bit left shift followed
by a 32-bit logical right shift keeps the low half. Reversing the two
operations would give a different result. The tests include that negative
control and symbolic Z3 checks of the emitted sequences.

For value flow, track the bits that must and may be set in a register or
aligned private word. For instance, after loading a byte, zero extending
the low 32 bits adds no information and changes no value. At a join, keep
only bits guaranteed by all predecessors and allow any bit possible on
either edge. A comparison can strengthen the state on its equality edge.
Keep the comparison itself. Forget the facts at loop headers, protected
intervals, calls and unknown operations. A partial or indirect write drops
all saved stack facts.

Eliminate scalar identities, use exact small immediate operands, and
compress a wide literal only if its sign-extended short form is identical.
A second liveness analysis can now remove unused nontrapping calculations.
Leave loads, stores and branch instructions in place. A division or
remainder whose denominator might be zero must remain. Keep the existing
account and store proof boundaries. The compiler skips these passes when
the relevant proof or layout requires its original instruction sequence.

## GitHub Actions experiment

[The workflow](../../.github/workflows/sdk-proof-mcp.yml) separately checks
out [the control](https://github.com/SrMessiSOL/rootbit/commit/848fb2d7c97dba7594dff7a445a2cd56007ed5dc)
on the runner. The two trial options share the control's
`frame_values=True` setting.

| Setting | Operations after the control |
| --- | --- |
| `shift_pairs=True` | Fold adjacent shifts |
| `flow_values=True` | Fold shifts, then simplify scalar values |

Read `flow-values.json` for both reports, including per-case CU and ELF
hashes. The comparison checks inputs, recorded state, control hashes and
individual costs against `frame-values.json`. The original dispatch
report lacks the IR digest, so the runner checks that digest between both
current trials. The 49 standalone models, two dispatch programs and two
native loops are separate populations. Neither trial may increase any
individual ELF size or transaction CU. The full trial must also stay
within the shift-only costs. The independent division replay adds 192
signed cases across eight parameter settings of two programs and writes
`division.txt`. It includes a shared incorrect remainder to show that
two matching builds can both fail the receipt oracle.

Only the local rewrites exercised by symbolic tests have symbolic
evidence. The signed examples measure a finite set of programs. They
establish neither whole-compiler equivalence nor a performance advantage
over another language.
