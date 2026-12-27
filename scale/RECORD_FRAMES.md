# Frame conditions for checked record assignments

## Contract before implementation

A runtime view captures an unsigned record index once, rejects any incomplete
record and rejects an index outside the available count. Each successful
assignment must replace exactly the selected member with its little-endian
representation. Preserve all other bytes of the record, other records, the
header, length and unrelated accounts. Check the intermediate low-word store
of a 128-bit field separately. At this point the high word must still have
its old value. Require the complete member after the second store. A signed
member uses two's complement, including its minimum value.

A narrow member at the end of a record can share a physical store with up
to seven earlier bytes. The window must remain inside one record and each
byte outside the member must retain its prior value. Check every assignment
in program order, even if the same field is overwritten.

Keep existing Rootbit syntax. The existing [word checker](WRITE_FRAMES.md)
allows changing the entire eight-byte window. Its arithmetic says nothing
about the merge mask, the selected member or the order of wide halves.
A final state comparison can miss a transient change. Check the record
expansion against an independent byte model before relying on the physical
write frame. Raw stores and clears do not declare member-level intent.

## Checking a program

Install the solver pinned in `tools/security/z3.lock`. Use a trusted
standalone program with checked integers and a mutable tail view.

~~~sh
python -I tools/check_records.py path/to/program.root
python -I tools/check_records.py --no-optimize path/to/program.root
python -B -m unittest discover -s tests -p 'test_record_frames.py'
~~~

The JSON report lists each logical assignment with its source line,
account, record, member, stride, byte offset and physical instruction PCs.
The `word_only` list separates raw stores and clears. A source without
a member assignment in scope cannot pass. The default scope covers
suffixes. Use `--fixed-regions` to include
[members of fixed opaque fields](FIXED_RECORD_FRAMES.md).

The checker recomputes packed offsets and strides from source declarations.
It checks that the typed expansion captures the index and guards before the
record location, and that the read and writes use that captured base. The
complete record fits for any admitted length and index. Each field touches
only its own bytes, even when the machine word overlaps several members.

Z3 checks an arbitrary old word and every representable new field value.
The model interprets the actual generated merge tree with unsigned range
checks. Constants that split words must be powers of two. To avoid
large carry chains in the solver, check that additions have disjoint sets
of bits and that subtractions need no borrow before reducing them to
bitwise operations. Require each resulting byte to match an independent
replacement, including the original high bytes after a low-half store.
An unsatisfied premise, timeout or unknown answer fails the check.

Check physical IR displacement, stride, account, read-modify-write operands
and wide remainder/quotient pair. Match each effect in order to the IR and
standalone ELF checked by the word verifier. The independent cue sheet and
ink palette exercise signed and unsigned wide fields, growth, composition,
loops, repeated writes and all three narrow widths. Negative controls change
the view expansion or the physical IR while leaving the source unchanged.

## Limits

The result is conditional on successful execution of the checked operation.
It inherits the word checker's entry, VM and scalar assumptions. It trusts
typed RHS evaluation, including the signed representation conversion,
the arithmetic helpers, source-to-site correspondence and scalar instruction
selection. The index and value can be arbitrary within their types. The
result does not certify that the application chose the correct index or
business value. It also does not prove control-flow reachability, atomic
rollback, account resize or whole-program equivalence. Unsupported expansion
and instruction patterns may reject valid programs conservatively.
