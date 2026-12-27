# Register lifetimes for checked handlers

## Contract before implementation

A checked expression keeps its existing spelling. For example,
`require balance >= requested + fee` must still evaluate the sum before
testing the comparison, report the original overflow or guard error and
leave the same accounts, fees and CPI sequence on rollback. A scalar
can stay in a register only for an interval where that register is free.
An optimization must preserve the branch targets and every path into a
loop, including the back edge. A call or an unknown effect must never
inherit a register assumption. Preserve the full machine interval for
each dynamic store, clear and terminal close. Replay the same options
on the emitted ELF in the independent write and record checks.

## Existing behavior and measurement

The fixed-layout scheduler and local arithmetic optimizer already use
registers. Large checked handlers also perform sequential spills and
reloads, including in conditions, nested expressions and outlined calls.
Simple deletion of an adjacent redundant reload will miss values whose
destination was overwritten. First measure the final linked bytes, stack
loads, stores and calls. Count instructions in the executable separately
from dynamic execution costs. Keep the previous build selectable and
compare identical input programs on each VM run.

Test an independent batch swap and unrelated checked state updates,
including late rollback, loop joins, aliased state and arithmetic error
order. Avoid any program-specific rule. Keep this option off by default
while validating the cost and scope.

## Implementation

Set `register_alloc=True` on `compile_program` or `bundle`. The option
applies to checked arithmetic. It needs no source or wire changes.
Standalone unoptimized compilation remains a control. For both word
and field checks supply the same option. Linked checks replay the
entire recipe and demand byte identity.

The allocator propagates live register and stack-word sets backwards
across named jumps, including back edges. A full aligned direct store
defines one word. Treat indirect reads, partial accesses and syscalls
conservatively. Unknown control flow or failure to reach a fixed point
within 32 sweeps keeps the prior implementation.

A dead store loses only its store instruction. Preserve the computation
of the value even if it may fail. For single-use words search up to 16
slots back to the reaching store. Use the eventual destination register
only when free across the interval. Reject an intervening entry, side
exit other than a literal error, conflicting access or observable call.
Retarget a preceding simple definition only when the original register
is dead. Keep the selected intervals disjoint and remap statement,
label and loop locations together. Keep dynamic writes intact.

For a shared procedure, take the union of the output registers needed
by its callers. Restore only the inputs to each individual continuation.
The error path still returns directly. The original outlining restrictions
and maximum frame size remain in effect.

## Evidence

| Independent signed VM series | ELF bytes before / after | Total CU before / after |
|---|---:|---:|
| Inventory with aliased bins, 8 cases | 2,184 / 2,104 | 4,870 / 4,634 |
| Batched SPL curve adapter, 16 cases | 16,176 / 15,952 | 74,512 / 72,816 |
| System transfer by CPI, 2 cases | 1,440 / 1,440 | 1,323 / 1,323 |

These totals include rejection paths. The adapter uses a local wire
format. The tests compare signed transaction bytes, account results,
errors, fees and inner instructions. Run `python -m unittest discover
-s tests -p 'test_register*.py'` with the pinned VM and solver.

Use `python tools/profile_elf.py program.so` to count slots in a canonical
Rootbit ELF. For an exact partition, pass an empty list as `_layout`
to the linker, then call `tools.profile_elf.profile(image, layout)`.
The counts are static. Rebased accesses through r1 and direct r10
accesses are classified separately. A smaller caller may change the
sharing opportunities elsewhere. Measure the entire image and workload.

This is a compiler analysis and finite differential testing. The machine
checks establish local write properties. They do not prove full
translation equivalence or a compute improvement for arbitrary programs.
