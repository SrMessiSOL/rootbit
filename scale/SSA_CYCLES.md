# Machine SSA across bounded loops and direct calls

## Required behavior

A value restricted to the low eight bits can pass through a low-byte mask
or a remainder by 257 unchanged. One incoming path outside that range
invalidates the rewrite, even if the path first reaches the operation on
a later iteration. Preserve every observable error and its position, all
writes, fees and rollback. A scalar callee may return an error as well as
a value. Account for every return when using its output.

## Implementation

[Machine SSA](../rb/machine_ssa.py) takes declared latch slots from the
compiler. A loop header must dominate its backedges. Backward liveness
runs to a fixed point. Each live header location gets a phi with all
entry and latch operands, including cyclic dependencies. A bound
annotation permits analysis of an edge. It never truncates a path.
Termination and the actual trip count are separate obligations.

[Unsigned intervals](../rb/machine_ssa_ranges.py) start with all external
inputs unknown. Widths bound scalar loads. A join takes the hull of its
incoming intervals. Wrapping arithmetic falls back to the entire word.
An increasing phi may widen to the entire word, then all equations must
stabilize. An unresolved value or budget exhaustion cancels the analysis.

The existing [checked cleanup pass](../rb/known_bits.py) can remove a
temporary's AND with a positive low-bit mask when the unsigned upper
bound fits that mask. It can also remove an immediate remainder when
the positive divisor exceeds that bound. These are integer identities.
No guard, memory access, call, branch or possibly zero divisor is
removed by the rule. The pass skips entry points, section boundaries,
protected regions and bodies with possible indirect writes before the
last latch. It compacts instructions and remaps labels only after a
complete successful analysis. It adds no compiler flag.

The post-link analysis reads relative offsets from direct local calls.
It builds contiguous per-function graphs for forward acyclic calls up
to depth eight. Each callee starts with unknown arguments and a private
frame. Its summaries include all returns on r0 through r5. Calls read
every non-frame register conservatively, introduce fresh versions for
caller-saved registers and preserve r6 through r9. The loop pass leaves
bodies with unresolved calls unchanged. A later [scalar return pass](SSA_RETURNS.md)
can use summaries after all callees are emitted. Unsupported control
transfers, indirect calls, external
writes in scalar callees and uninitialized frame words are rejected.
The analysis assumes valid typed memory with external accounts separate
from stack frames. It establishes neither general memory alias safety
nor CPI behavior, loop termination or a kernel-checked proof.

## Reproduce

Use a disposable GitHub Actions checkout with the repository's pinned
LiteSVM and solver packages. Run from the root.

~~~sh
PYTHONPATH="$PWD:$PWD/tests" python -B -m unittest -v test_ssa_cycles test_machine_ssa test_known_bits test_join_guard
~~~

[Tests](../tests/test_ssa_cycles.py) compare two independent instruction
rules with an integer model and signed VM executions. Each run logs the
input, the program sizes and compute before and after cleanup, including
a later assignment that must retain the operation. Separate checked
Rootbit examples go through the unified profile with a variable loop
and nested native functions. They check zero trips, a cap rejection,
overflow after an earlier write, and a failing second update. The tiny
instruction kernels are controlled test inputs, not a broad performance
benchmark. Results for production programs must be measured separately.
