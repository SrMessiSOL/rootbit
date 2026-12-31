# Removing redundant operations on scalar returns

## Expected behavior

A checked function can normalize a value before returning it. For
example, `hour(x) = x % 24` followed by `hour(x) % 60` must return
the same value as `hour(x)` on every input. A second caller can use
the same callee with a different modulus. Only a modulus greater than
the largest possible result can be removed by this rule.

Another program updates a packed status word. After a checked increment,
it calls a function that returns the high byte. Applying `% 256` to that
return is redundant. An overflow must
still fail before a later authorization check. A late rejection must
roll back all earlier writes. Preserve the actual calls, the status
checks and the ordering of all memory operations.

The earlier [loop pass](SSA_CYCLES.md) skips bodies with unresolved
calls. Source inference already removes some total calls. The remaining
calls need final callee bodies and a proof at the exact machine use.

## Scope and assumptions

The [return pass](../rb/machine_ssa_returns.py) runs in checked
`flow_values` builds after emitting the functions and before encoding
the instructions. It checks every provisional local call against the
emitter's call sites and section entries. It resolves symbolic branches
on a copy and requires the [machine SSA](../rb/machine_ssa.py) subset
with bounded, forward, nonrecursive calls, private aligned frame words,
and no external writes from callees. Unknown callees, syscalls, wide
helpers, ambiguous relocations and incomplete analyses disable the pass.
The typed VM layout separates external memory from private frames.

All arguments start unconstrained. The interval includes every reachable
return, including checked failures. The original rule reads the r2 SSA
definition of a call directly. [Transport through copies and joins](SSA_TRANSPORT.md)
extends this proof to eligible uses of r2 through r9.
For a positive signed 32-bit immediate `k`, remove only the following
unsigned operations.

* `r2 % k` when the upper bound is strictly less than `k`.
* `r2 & k` when `k` consists entirely of contiguous low ones and the
  upper bound is at most `k`. This is a machine rule. Checked source
  expressions currently have no bitwise operator.

Both identities preserve the entire word and cannot trap. Labels,
section starts, loop latches and protected write regions are excluded.
One compaction updates labels, sections, loop metadata and both ends
of **every** call, including calls inside a later function. No store,
call or status branch is removed or reordered. This is an optimization
under the compiler ABI assumptions. It does not prove general aliasing,
termination or whole-program equivalence.

## Reproduction

Run in GitHub Actions with the pinned LiteSVM dependencies and the
unified experimental profile. Use the same checkout for each pair.

~~~sh
PYTHONPATH="$PWD:$PWD/tests" python -B -m unittest -v test_ssa_returns test_ssa_cycles
~~~

[The tests](../tests/test_ssa_returns.py) disable just this pass for
the comparison image. They decode the actual ELFs and compare all
retained instructions, branch destinations and local call targets.
Each positive program should lose one 8-byte instruction. Changing
the first modulus from 60 to 23 must preserve every byte. An input of
23 distinguishes that case from an incorrect rewrite. Additional
machine controls exercise a mask with a missing bit, a wider error
return, an intervening write, external effects and mismatched targets.

Signed LiteSVM transactions check the independent integer results,
the first reported custom error, account rollback, absence of inner
calls and the two-signature fee. The log reports hashes, sizes, input
bytes and compute units for each comparison. The examples isolate the
rewrite. They do not estimate typical savings for other programs.
