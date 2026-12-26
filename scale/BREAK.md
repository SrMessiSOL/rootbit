# Checked loop exits

## Behavior before implementation

A search can finish as soon as it finds a matching element. Source should
show that later elements are never read on that path.

    for i in 0..len(book.items)
        if book.items[i] == target
            book.first = i
            break
        end
    done

A bare `break` must exit exactly the nearest enclosing counted loop and
resume after its latch. Preserve prior local and account mutations subject
to transaction rollback. Evaluate each bound and all reached guards in
their original order. Skip subsequent errors and the latch on a taken exit.
A later failure still rolls back every write. Reject the statement outside
a loop, across functions or with operands. Retain the existing bound checks,
nesting limits and checked numeric semantics.

The initial fixed-loop counter failed in analysis with
`semantic line 7: invalid statement break`. A boolean sentinel could
suppress later writes but would keep evaluating loop conditions and
indices. Early termination should be available in the language.
No proof, legacy expansion, arbitrary jump or general recursion is implied.

## Design and scope

Use a statement, never an expression. A checked scalar function can exit
its own loop. The analyzer creates a fresh loop stack for each function
and validates even unused bodies before lowering calls. An exit outside
that stack is an error even when the call site is inside a loop. Reject
sources that require legacy or mixed expansion. No group loop support.
Ordinary conditions and arithmetic remain checked on every reached path.

The typed statement carries the exit's line number. The appended RB 7.0
opcode has no operands and requires checked bit 0 and bit 4 (0x10).
The decoder rejects incompatible or inconsistent headers and malformed
operands. The compiler verifies loop nesting, emits an unconditional
forward jump to the innermost exit, and retains the same loop back-edge
limit. Dynamic loops reuse the zero-trip label. Fixed loops allocate one
exit label on demand. All exits from one loop share its label. Normal
lexical cleanup still happens at the loop boundary during compilation.
The static cost estimate remains conservative. Verification rejects loop
proofs, and application code cannot name a physical jump target.

## Regression evidence

[Tests](../tests/test_break.py) cover 49 LiteSVM executions. These include
a first-match search through a length-checked array, a triangular cell
count with an inner function and fixed loops, and an interval counter
with a runtime bound. The two main programs were checked with optimization
on and off. Other cases exercise an exit before an error, a failure after
an exit, multiple exits, zero and excessive lengths, two loop latches,
branch scope, local storage reuse, skipped reads and account rollback.
The earlier reader at 27d0844 rejected each of the three new binaries.
Replacing the exits with true guards produced byte-identical RBB and ELF
for all three programs against that reader and compiler.

    python -m unittest discover -s tests -p test_break.py
    python -m unittest discover -s tests -p test_native_loops.py
    python -m unittest discover -s tests -p test_ordered_validation.py
    python -m unittest discover -s tests -p test_runtime_data.py
    python -m unittest discover -s tests -p 'test_ir*.py'

These 38 targeted tests passed. This local experimental change contributes
to C07/C08 regression coverage and leaves all release decisions open.
