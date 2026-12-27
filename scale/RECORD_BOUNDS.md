# Induction bounds for record reads

A checked record loop should read a field from each declared record and
return the original first error on a bad offset, excessive trip count
or invalid account. An existing load8 through load64 inside a sum needs
no new syntax. The existing prefix proof admits only constant offsets.
For an affine offset B + S*i, require a loop from zero, positive constant
stride, a checked trip cap N and a validated extent E. Every intermediate
expression must fit in a word. The entire field must satisfy
B + S*(N-1) + width <= E. Check at the final access and retain runtime
guards on unsupported expressions. In particular, no inference from a
previous loop, mutable offset, data-dependent stride or unrelated branch
can justify a later load. Check the actual bounds and final access
instructions after linking. Retest across unrelated programs.

## Reusing an ordered key search

A client may need a price and then a validity period in separate scopes.
Only carry a successful selection to an adjacent lookup of the same key
field on a read-only fixed account, through straight-line code and with
the same record size. Reuse the pointer. Read the requested data again.
Decline across branches, loop edges, CPIs, mutation of the source, a
different field, an offset probe or a different size. Re-establish the
binding before the next load. The first failure and all writes on the
successful path must remain unchanged.

## Evidence and scope

Set `typed_ranges=True, record_bounds=True` on the dispatcher and request
`check_bundle(..., reads=True)` with the same build options. A fixed extent,
the guaranteed minimum of a prefix, or an unconditional checked equality on
its actual length supplies E. A length equality cannot be carried through
an account lifecycle or invocation. For a prefix the checker follows the
predecessors of the use to the physical length comparison. It checks the
private induction slot, loop header, increment and strict branch, derives
the field expression again and checks the unsigned address bounds with
Z3. This assumes valid loader-provided account regions and the existing
ABI and frame invariants. It does not certify arbitrary pointer arithmetic,
general variable-trip loops, or all writes in a program.

Run `python -B -m unittest discover -s tests -p test_record_bounds.py -v`.
Both builds use typed ranges, register allocation and decode-first dispatch.
Only the record option changes. The signed cases include a final record
ending at the last byte, a shorter prefix, a bad last flag and a different
second key after a provisional write.

| Successful case | Prior bytes | Current bytes | Prior CU | Current CU |
| --- | ---: | ---: | ---: | ---: |
| Fixed four-record meter | 1,160 | 1,048 | 189 | 153 |
| Meter with an explicit length check | 1,224 | 1,112 | 195 | 159 |
| Seven flags | 1,056 | 976 | 273 | 211 |
| Two reads of one selected rate | 1,728 | 1,392 | 225 | 181 |

The original prefix check still rejects at 62 CU in both builds. A
different second key keeps the second search, error 81 and rollback at
203 CU. The tests also alter individual instructions and redirect control
around the length check. Each affected certificate must fail.
