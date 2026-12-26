# Checked native wide calls

A pure helper on one or two u128 values can return a u128 across a real sBPF call. The same rule applies to i128. Parameters and result must have the same type. Unsupported types and cyclic or invalid dependencies fail during analysis. Checked arithmetic must return the same result or error as expansion at the call site. State changes before a failing call roll back with the transaction.

~~~text
native fn combine(x:i128, y:i128) -> i128 = x + y
~~~

The two 64-bit words travel low first in r2/r3 and, for the second argument, r4/r5. Results travel in r2/r3 with status in r0. This is an internal calling convention. It does not change the external account ABI. The source capability is recorded in RB 7.0. See [format](../VERSIONING.md), [implementation](../rb/wide_calls.py) and [differential tests](../tests/test_wide_calls.py).

Run `python -B -m unittest discover -s tests -p test_wide_calls.py -v` with solders installed. Compare native and expanded code with optimization on and off, including signed minimum and failure paths. Passing these cases does not extend the proof engine to arbitrary effectful or recursive calls.
