# Native counted loops in v4

Branch experiment/v4-scale, based on the scaling baseline 75d1ec3.
The language remains the product. No new toolchain, service or release.

## Behavioral contract

Use the existing half-open range. Evaluate each body in source order. The
index is read-only and disappears at done. Accumulators declared before the
loop persist. A failed requirement returns its original code. A checked
arithmetic error stops the loop. Solana rolls back previously written state
on transaction failure. This is a runtime guarantee tested in LiteSVM.

The second program in tests/test_native_loops.py accumulates inventory
in a mutable local, selects a different increment above a cutoff, writes
the account each iteration and can reject on the final item. Its oracle
is initial + N + min(cutoff,N), or the initial balance on failure. It does
not reuse the financial recurrence or its arithmetic. A third program
accumulates i+j across nested loops, with a triangular-number oracle.

## Decisions and failures

1. The v4 frontend rejected 65 before lowering. The initial tests failed
   at that limit and on the absent native option. The existing syntax
   already expresses the desired behavior. Keep it.
2. Keep the previous default for counts through 64. This preserves compact
   hot paths and old binaries. Native mode is automatic above that boundary
   and selectable via --native-loops for all ranges. The boundary comes
   from source compatibility. It is not a cost threshold. No program names,
   hashes, instruction positions or observed benchmark sizes affect lowering.
3. Adapt the experimental compiler's counted index, branch back to a loop
   header and lexical scope semantics (d595204, experiments/compiler/src/lib.rs
   and src/sbpf.rs). Its contract lowering also isolates the loop counter
   from arithmetic scratch. Use v4 reserve, labels, branch, repeat_bounds
   and checked statements. No Rust code or second frontend is embedded.
4. Append for and done to the binary instruction table without changing
   historical tags. Older decoders cannot handle the new records. The CLI
   source -> RBB -> ELF path reproduced the direct native ELF. The choice
   is recorded at source lowering, not selected again from a compiled RBB.
5. Allocate one 8-byte stack slot per active index. Only the latch increments
   the counter. Require a positive literal, depth <= 8 and product <= 65535
   across simultaneously native loops. The product is a conservative compiler
   guard on nested iteration counts, not a CU guarantee. Sequential loops
   add work. Array limits are independent. A native index is a runtime value.
6. Temporarily disable modern straight-line rewrites for programs containing
   native loops. Existing facts and register liveness do not model back edges.
   This may also cost CU outside the loop. No adaptive policy until measured
   across more programs. Reject branch crossings, shadowing, index writes,
   loop-local escape, close or CPI inside a loop, and unsupported proof requests.
   No general while semantics or formal induction claim. The local simulator
   has a separate 100000-step limit. Use LiteSVM for larger runs.
7. First nested profile was wrong. A 4 by 3 loop ran in 204 CU while the
   estimate was 132. Reverse traversal saw the outer latch before the inner
   cost. Compute retry costs recursively and cache them. Charge full nested
   traversals and helper calls, conservatively including skipped branches.
   Add a regression and check every runtime sample against its instruction
   upper bound. These samples have no syscalls. This is not a fee estimator.
8. Historical tests in the Windows checkout encountered CRLF digest drift,
   absent jsonschema and a Windows symlink privilege failure. Compare with
   the pristine baseline and rerun using LF and local dependencies. Never
   update reference outputs to mask a mismatch.

## Evidence

See [all native and expanded runs](evidence/native.csv). For the recurrence
at 64 iterations the native branch uses 728 bytes and 1194 CU, versus 7656
bytes and 928 CU expanded. The previous experimental compiler measured
1416 bytes and 4390 CU. The small code tradeoff depends on the body.
Inventory at 64 with cutoff zero used 784 bytes and 1382 CU native versus
9176 bytes and 732 CU expanded. At 65 and 257 the recurrence is still
728 bytes. These results apply to the checked inputs only.

Reproduce from this checkout with the existing Compare checkout, solders
and the Rust and Anchor artifacts described in README.md. No RPC or live
keys are needed. The historical CSV is the baseline, never regenerated here.

    python -m unittest discover -s tests -p test_native_loops.py
    python scale/native.py ../compare ../native-reg
    python scale/regress.py ../compare ../scale-v0 ../native-reg

The last command rebuilds 16 Rootbit ELFs and reuses the exact previously
measured Rust and Anchor ELFs. Both tables (1614 + 216 rows) must match
including hashes, CU, result codes and state checks. The 610 rows per
implementation include four duplicates. This is a regression test, not a
new cross-toolchain ranking. The previous target mismatch still applies.

## Test log

The initial Windows baseline had 96 tests and the experimental run at that
point had 100. Both reported the same three failures, five errors and one
skip. The LF run passed 97/100. Rerunning the ABI and activity modules with
jsonschema and cryptography installed passed all six tests. The remaining
historical test_style.Style.test_roundtrip cannot create its symlink on
this Windows host (WinError 1314). No skip or weakened assertion was added.
The final dedicated loop suite passed 11/11, including local simulation,
scope, native IR and budget checks. The final LiteSVM run matched 132/132,
including the corrected 204-instruction nested bound, and the 1830 corpus
rows matched the archived evidence. No claim of a fully green release suite.
