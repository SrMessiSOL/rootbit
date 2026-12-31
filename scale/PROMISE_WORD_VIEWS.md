# Fixed opaque word views in independent promises

An explicitly aligned field such as a fixed `opaque32` account region may be
declared as `words32` in a separate .promise layout. It is still the same
physical opaque field in Rootbit and sBPF. Every word has a fresh independent
initial value. Only exactly sized, aligned regions up to 4096 bytes are
admitted. The contract must account for every word with clear_words,
keep_words, or individual region.__wordN assignments. Undeclared accesses,
unsupported stores, size discrepancies and missing effects fail closed.
Unchanged scalar fields before and after the region are included.

The warehouse example writes four slots and preserves the surrounding audit
word. Both standalone and actual linked images are checked; three writes,
a preservation claim on a clear, and malformed views are negative controls.
No source syntax, IR or code-generation changes. This does not model arbitrary
byte accesses, dynamic records, close/lamport effects, CPI or unbounded loops.

Numeric promise constants use their exact unsigned bit widths; arithmetic
still widens for mathematical results instead of wrapping. The expression
test compares a nested product/quotient against Python integer arithmetic
including the maximum u64 input. Solver or VM limitations remain fail-closed.
