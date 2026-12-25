# Typed actions and native arithmetic

## Contract

Specify observable behavior first, choose the source expression, then test
the generated program. An instruction either commits its ordered writes or
fails with no changes to the program records. Transaction fees are outside
that claim. A writable role also permits reading. Signer presence and stored
identity are separate checks. Statement order determines the first error
after routing and account validation.

## Architecture

1. semantic.resolve binds names, permissions, types, explicit casts, checked
   expressions and ordered guards/stores. No byte widths, input sizes, account
   offsets or loader constants occur in the resolved operation.
2. wire.Layout assigns packed little-endian addresses once. ABI descriptors
   expose record-relative offsets. The sBPF backend obtains loader-relative
   addresses from the same layout. Clients use the ABI.
3. native.compile_layouts emits a single assembler stream with shared error
   exits. The router uses the existing loader on anonymous account slots.
   It passes the same account pointers to the selected operation. Only that
   operation checks flags, record sizes and ownership. At a given account
   count a length mismatch still retries the next declared payload size.
   There is no generated Rootbit source, second parse of a matching record
   set or copying of linked machine-code fragments.

The public compiler, legacy adapter and formal verifier have not migrated.
The anonymous envelope still depends on Compiler.parse_input's register
conventions and length error. Factor that interface out before adding CPI.
Do not treat the experimental Python AST adapter as a language specification.

## Arithmetic

Checked i/u8 through i/u128. Signed division truncates toward zero. Both
MIN / -1 and MIN % -1 overflow. Error 11 means overflow, 12 means zero
divisor here. The legacy compiler uses 11 for zero divisors too. Resolve
that difference before migration.

If every expression fits unsigned machine words, keep account pointers live
and generate checked word operations. Otherwise use the sign/magnitude
backend throughout the instruction. Both paths share the product guard.
This conservative choice avoids live register conflicts, but a single signed
expression forfeits the fast path. Unrolled 128-bit multiply and division
can exhaust program budgets. Neither path consults application names,
tags, benchmark data or program hashes to select arithmetic.

## Costs and reproducibility

From the repository root with Python, rustc, Node and solders 0.29.0:

    python -m unittest discover -s tests -p test_action_integers.py -v
    python -m unittest discover -s tests -p test_native_actions.py -v
    python -m unittest discover -s tests -p test_actions.py -v
    python -m unittest discover -s tests -p test_credit.py -v
    python -c "import sys; sys.path.insert(0,'tests'); from test_credit import exercise; print(exercise(True))"

Check for skips. Rust and LiteSVM consume the same seeded inputs through
a Python reference. The VM tests both modes, exact bytes and error handling.
The numeric cmp vector tests less-than only. These samples are not a proof.

Optimized ELF bytes and successful transaction CU on the same local VM.
Orders reserve three units at price seven. Credit uses the maximum observed
successful cost per instruction. Tests enforce the first numeric column as
a ceiling for each program. The thresholds sit outside the compiler.

| Orders | 158fbe8 | b191c35 | Revised |
| --- | ---: | ---: | ---: |
| ELF bytes | 4952 | 8496 | 3376 |
| Reserve CU | 141 | 252 | 118 |
| Approve CU | 130 | 187 | 103 |
| Cancel CU | 141 | 229 | 116 |
| Deliver CU | 132 | 189 | 105 |
| Inspect CU | 52 | 83 | 42 |

| Revolving credit | b191c35 | Revised |
| --- | ---: | ---: |
| ELF bytes | 14072 | 5376 |
| Open CU | 242 | 113 |
| Draw CU | 546 | 231 |
| Repay CU | 349 | 162 |
| Close CU | 217 | 131 |

For the historical credit measurement, run the new credit.py and
test_credit.py against the modules from b191c35. Credit was written after
the backend change. Its test constructs wire data independently of the SDK
and models cumulative draws, repayments and fees. Pool cash plus wallet
balance plus collected fees stays constant. At 125 basis points the model
uses floor(amount / 80). A failed last store must revert prior writes.

## What this does not establish

Credit is a bounded internal ledger on provisioned records. The ceiling
limits principal to 10^12 units, so multiplying a valid draw by at most
10,000 basis points fits u64. Real token settlement, account creation,
time-based accrual, loops, functions and Rust migration remain out of scope.
The example required string composition for shared guards, repeated record
declarations across access modes and a stored last_fee for reuse. Introduce
typed local bindings and reusable record types before adding more examples.
Test against an independently authored program before claiming portability.
