# Checked bounded while loops

## Contract under test

A program can stop based on the current data, without baking a synthetic
loop index into its business logic. A natural signed thermostat update is

    while probe.temp < threshold limit 4
        require step != 0 else 25
        probe.temp = probe.temp + step
        probe.ticks = probe.ticks + 1
    done

Reevaluate the complete condition at the top of each iteration, including
checked arithmetic. A false condition accepts even after the final allowed
body. A true condition after that many iterations fails with code 13 before
the next body. A condition failure has priority over this cap error.
A taken break skips the next condition and exits the nearest loop only.
Unreached errors must not execute. Any failure rolls back earlier writes.

The explicit cap is a source contract and a static bound. A specific VM
budget may run out earlier. None of these checks grants a higher budget
or proves termination without a cap.

## Control flow and limits

The language accepts one checked integer comparison over types up to 128
bits. Literals and conversions follow ordinary expression typing. The
limit is a positive decimal literal. The physical trip count includes one
extra evaluation of the predicate. A single while limit can reach
2,147,483,646 with the existing immediate representation. Keep the product
of the active bounds below 2^31 when entering a while. Entering a counted
loop retains its earlier product limit of 65,535. Both constructs retain a
maximum nesting depth of eight. A call may pass analysis in isolation and
still exceed the product after expansion. The emitter also checks the
combined bound. The loop verifier remains unavailable.

The physical loop uses the private iteration counter and repeats the
lowered comparison. A false predicate jumps beyond the latch. Otherwise
the count must be less than the source limit before the body may run.
That ordering distinguishes a checked error in the final predicate from
an unsatisfied limit. A compiler that silently stopped at the last
iteration would accept unfinished work.

RB 7.0 uses the next statement tag for this loop, with checked bit 0,
exit bit 4 and while bit 5. The ordinary combined byte is 0x31. The
reader extracted from 27d0844 rejected the five new sample binaries.
As a compatibility control I replaced every while header with a fixed
counted loop of the same literal bound and a fresh index, and explicit
break statements with a true guard. The earlier and current compilers
produced identical RB and ELF bytes on all five of those controls.
The controls test encoding stability. Their behavior need not match
the original while programs.

## Failures and evidence

The first decoder accepted a raw 0x21 record for a loop missing its
local guard. It built a 344-byte program which could only count. The
current decoder requires the exit bit and an adjacent test, exit,
end and counter check at that loop's own lexical depth. Ten malformed
variants cover mismatched counters, relation, bounds, missing exits,
a gap before the limit check and guards in other scopes. This is a
structural rule. It cannot recover the full source predicate from
arbitrary manually assembled physical statements or prove that a
claimed source produced those statements.

[Executable tests](../tests/test_checked_while.py) run locally with
solders and LiteSVM. The expected arithmetic uses independent host
comparisons and math.gcd. Each transaction checks exact account bytes
or rollback, expected error identity, absence of CPI and that measured
cost is within the static estimate in these syscall-free examples.

| Case | VM executions | What is checked |
|---|---:|---|
| Signed thermal controller | 16 | Zero trips, exact last step, cap, first body rejection, overflow, minimum signed value, optimization on and off |
| Euclidean reduction | 8 | u128 remainder and mutation inside a function, zero values and limb boundaries |
| Comparison matrix | 396 | All ten signed and unsigned scalar types, six relations, endpoints and 64-bit limb crossings |
| Predicate precedence | 7 | Initial and terminal division errors, first body rejection, post-loop rejection, explicit break before terminal division |
| Function in predicate | 14 | Reevaluation, nested limit, failure order and rollback |
| Function in body | 6 | Lexically independent exits in the helper and caller |
| Total | 447 | Local signed synthetic transactions |

The thermal example's ELF remained 2,896 bytes when increasing its cap
from 4 to 200,000. Its static upper bound increased from 1,450 to
58,600,278 instructions. This directly limits the utility of very high
caps. The VM can stop an execution long before the logical cap. A larger
bound does not establish that a program fits within any production budget.

    python -m unittest discover -s tests -p test_checked_while.py
    python -m unittest discover -s tests -p test_break.py
    python -m unittest discover -s tests -p test_native_loops.py

These are local C07/C08 experiments. They leave the release gates open.
