# Promise driven development

Start with the behavior a user depends on. For example, a proposal can
be finalized once. If support equals opposition it must lose, even when
the threshold is met. Computing that threshold and supplying the correct
snapshot are separate obligations. A list of writable fields cannot
distinguish two different policies on ties.

Write down the domain, the exact accepted requests and the effect on
every field before implementing the operation. Keep that description
separate from the executable source. A reviewer must still decide if
the requirements are complete, if the domain is realistic, and which
histories need separate guarantees. For example, one unused ballot
does not establish unique allocation of voting power across proposals.
Count the promise and implementation in human review. Keep the reusable
proof machinery in the trusted toolchain and document its assumptions.

## A small contract

~~~text
source decision.root
input revision:u64
account state signer mut owned version:u64 yes:u64 deny:u64 required:u64 status:u8
allow state.status == 0 and revision == state.version and revision < 18446744073709551615
set state.status = 1 if state.yes >= state.required and state.yes > state.deny else 2
set state.version = revision + 1
keep state.yes state.deny state.required
~~~

All expressions refer to the initial state. The reviewer provides
the packed layout and roles independently. An eligible call has a
signing, writable account owned by the program and satisfies every
`allow` clause. Require at least one eligible input. Compare this
specification with the final machine code in both directions.

* **OnlyIf** Every successful execution must be eligible.
* **Works** Every eligible input must reach a successful exit.
* **Effect** Every successful exit must give the stated value to
  each field. A `keep` clause requires the original value.

Use unsigned mathematical expressions. Addition and multiplication
preserve the full result. Negative differences and division by zero
are undefined. Reject an undefined policy in its evaluation domain.
Check all paths, including failure exits. Unsupported operations,
missing output fields, solver uncertainty and mismatching bytes cannot
receive a proof. Neither a failed check nor a counterexample may
leave an output image. Avoid changing code generation for a proof.

## Scope

The experiment starts at the first sBPF instruction on one distinct
fixed account, exact input lengths, valid pointers and a well-formed
ABI. Signer and writable flags and the owner relationship vary.
The environment supplies sufficient compute and valid loader and
VM behavior. Trust the layout parser, interpreter and solver. The
current subset covers forward branches, scalar u8 and u64 fields,
and private aligned stack words. Loops, calls, CPI, clock reads,
dynamic regions and wider account fields are outside it. Rejection
means a nonzero return. Exact error precedence, transaction rollback,
intermediate writes, costs and liveness across multiple calls need
separate evidence. No claim is made about deployed bytes or upgrades.

The distinctions follow the [Lean operation table](https://github.com/aeyakovenko/percolator-lean/blob/26b0e06d26e6dd5a732229a7dab22d486603645c/OPS.md).
The matrix retains its own pinned comparison. Only an identical ELF and
source belong in a measured row. A separate decision example does not
certify the governance protocol.

## Reproduce the checks

Use trusted local files and the pinned `z3-solver==4.13.4.0`. From
the project root, use a fresh output path. Running without an output
argument keeps the image in memory.

~~~sh
python -B rootbit.py certify scale/promises/decision.promise -o decision.so
python -B rootbit.py certify scale/promises/decision.promise --against decision.so
python -B rootbit.py certify scale/promises/transfer_checked.promise --compact
python -B rootbit.py certify scale/promises/governance.property
python -B -m unittest discover -s tests -p test_certify.py
~~~

Use `rootbit certify` with a locally installed candidate. The source
path is relative to the declaration. The profile matches the matrix
candidate. `--compact` also enables compact predicates and checks the
resulting ELF afresh. Use the same profile for `--against`. The report
binds the original source, declaration and image by SHA-256. Only
`proved` exits successfully. A `refuted` result supplies a symbolic
witness for each failing obligation. A solver timeout, unsupported
image, missing dependency or invalid declaration is `inconclusive`.
The report is evidence for review, not a portable proof object.

Use `#` for comments. After the source, input and one account line,
write one or more `allow` predicates, then `set` or `keep` once per
field. Multiple predicates must all hold. Expressions accept unsigned
64-bit decimal literals, comparisons, `and`, `or`, `+`, `-`, `*`, `//`,
`%` and `x if condition else y`. Boolean expressions short-circuit.
The evaluator limits intermediate expressions to 256 bits.

For a narrower claim use a `.property` file. Replace `allow` with
`when`, specify the fields of interest and supply an `example` with
all input and initial field values. This example must reach an eligible
success. It prevents an impossible example from passing. The solver
then checks **all** eligible successful executions for the declared
effect. The report calls it `ConditionalEffect`. It establishes
neither availability nor exclusion of unauthorized requests.

For [the actual governance row](promises/governance.property) an
accepted finalization with no more support than opposition must set
the losing status. A separate LiteSVM test runs the same signed
50-50 vote, threshold 40, on the measured build and on a variant
allowing ties. Only the original satisfies the property. Calculating
the threshold correctly, admitting every valid request and preserving
the other fields remain separate obligations for this row.

The first repeated `range_quote` run sometimes timed out comparing
the high bit of a widened difference. For unsigned `a - b`, check
`a >= b` at the full width of both operands. On that domain the
difference is between zero and `a`, so its representation needs only
the original width of `a`. In particular, a 65-bit sum on the right
still participates in the guard before projecting the difference.
The solver time limit and the contract remain unchanged.

For a direct unsigned floor division compared with zero, preserve
the nonzero divisor guard. On that path `x // d == 0` is equivalent
to `x < d`. This simplification affects only the solver. A reachable
division by zero still fails the exit coverage check.

## Review boundaries

The verifier binds the independent field offsets and permissions to
the decoded program, then interprets the emitted bytes from PC zero.
Unknown memory locations, pointers used as scalars, unsupported
instructions and excessive paths stop the proof. It varies account
permissions, requires coverage of all machine exits and uses exact
unsigned bit vectors for machine words. The contract evaluator widens
mathematical intermediates independently. Proofs depend on this
interpreter, the ABI model, the solver and the stated environment.
See [the reports](matrix/PROMISES.md) for the separate evidence on
execution cost, application histories and the code a reader must inspect.
