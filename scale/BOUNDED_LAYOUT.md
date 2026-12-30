# Bounded loops with an unchanged input-pointer map

This opt-in experiment extends the fixed-layout pass from #101 at `5ed6346e`.
The new cases use its signed transaction runner.

## Behavior and assumptions

Keep the Rootbit forms `for i in 0..3` and `for i in 0..n limit 1000`.
Preserve account and data checks in execution order, including duplicate
markers, arithmetic failure after earlier writes, zero trips, excess counts
and rollback of prior instructions. Process a single scalar loop in a
standalone checked program only under the existing fixed-layout opt-in.
The trusted compiler already bounds this loop and emits one conditional
latch in `end_loop`. This pass never uses the maximum count to infer a
field value or eliminate an error. It relies on the existing proof of
the immutable counter and bound. It does not certify arbitrary bytecode.

Before the first header instruction, take a copy of every tracked register
and private aligned frame-word displacement. The normal forward-edge
agreement rule still applies at every join including the header and exits.
A second visit is permitted only if the entire map is identical before
the marked conditional latch. Scalar registers may hold different numbers
on later iterations, but their values agree between the two profiles.
Induction therefore preserves each accessed byte and scalar branch
decision, including any exit or rejection. All memory operations that read
or update account values still execute at their original points. Even a
single changed pointer, unrecognized branch, untracked address, additional
loop or private word disagreement cancels the complete rewrite.

The current emitter uses `r2 < count` or `r2 < r3`, records at most
`count - 1` retries, and the original compactor remaps both the branch
and its target. This pass requires that shape, a nonempty relocated body,
a nonzero header opcode and a bound from 2 through 65,535. It does not
recognize while loops, loops folded to a single trip, nested/sequential
loops, shared stack slots, indexed memory, account groups, variable account
sizes, pointer arithmetic by a register, protected write regions or calls.
In particular, a loop over 1,000 scalar updates is different from indexing
1,000 records. Removing the native-loop gate alone cannot handle arrays.
A fourth ordinary account also moves the end of the input beyond the
positive 16-bit displacement range even for four empty records.

## GitHub Actions checks

On the intended candidate using the repository's pinned Python and
LiteSVM dependencies, run the following in GitHub Actions.

~~~sh
python -B -m unittest discover -s tests -p 'test_fixed_layout*.py' -v
python -B -m scale.matrix.fixed_layout --out layout-loop.json
python -B -m scale.matrix.fixed_layout --combined --out incremental-loop.json
python -B -m scale.matrix.fixed_layout --all-passes --out all-loop.json
~~~

The additional tests use a closed-form triangular sum over a runtime
count and a two-account, three-instalment transfer model. They include a
shared wrong-transfer control, a late failure after a previous successful
instruction, mismatched register and frame facts, indexed input and a
relocated latch check against the emitted instruction bytes. The ordinary
and combined matrices remain separate. A change in a published reference
digest needs an explanation before any reference is revised.
