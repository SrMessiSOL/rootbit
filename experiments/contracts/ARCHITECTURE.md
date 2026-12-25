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

| Revolving credit | b191c35 | a5454ef | With locals |
| --- | ---: | ---: | ---: |
| ELF bytes | 14072 | 5376 | 5408 |
| Open CU | 242 | 113 | 113 |
| Draw CU | 546 | 231 | 235 |
| Repay CU | 349 | 162 | 162 |
| Close CU | 217 | 131 | 131 |

For the historical credit measurement, run credit.py and
test_credit.py from a5454ef against the modules from b191c35. Credit was written after
the backend change. Its test constructs wire data independently of the SDK
and models cumulative draws, repayments and fees. Pool cash plus wallet
balance plus collected fees stays constant. At 125 basis points the model
uses floor(amount / 80). A failed last store must revert prior writes.

## Locals, records and functions

A declaration such as `let fee: u64 = charge(amount, pool.bps)` snapshots its
value into a checked stack slot. Locals are immutable, action-scoped and
absent from instruction data and account layouts. Flat named Struct records
reuse field order across access modes. Conflicting definitions are rejected.

A Function is a closed scalar expression. Its typed arguments are evaluated
once from left to right, including unused arguments. A call must be the entire
right-hand side of a local binding or assignment. Bodies cannot access caller
accounts or other functions. Calls lower to temporary bindings and the typed
expression. No recursion, dynamic calls, closures or stack-slot reuse yet.
These declarations are exposed via the Python experimental frontend. The
public .root grammar is unchanged.

The credit example drops last_fee from the line. Its packed size changes
from 89 to 81 bytes. Old data requires an explicit migration. The fee was
not a required ledger output. Applications requiring a fee history must
preserve it. The new layout makes this a comparison of two application
versions, not a pure compiler optimization.

## External reference

See [Anchor counter replay](ANCHOR_COUNTER.md). Credit remains a bounded
internal ledger. Its ceiling limits principal to 10^12 units, so multiplying
a valid draw by at most 10,000 basis points fits u64. Token settlement,
time-based accrual, loops and automatic Rust translation remain open.
