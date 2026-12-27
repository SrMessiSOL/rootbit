# Clearing undeclared suffix data

## C07/C08 behavior specified before implementation

A checked program can declare a writable owned prefix of an existing account.
A [growth layout](GROW_ZERO_TAIL.md) also supports this operation after
entry has extended any short input to its declared minimum.
A fresh variable-length object sometimes needs its unused trailing storage
cleared, independently of the declared fields. Keep the default preserving
every undeclared byte. Make clearing an explicit operation.

    account log mut owned prefix kind:u8 seq:u64
    if log.kind == 0
        zero_tail(log)
    end

Clear exactly [declared prefix byte length, current data length). Leave
the prefix, length, metadata, neighboring accounts and input untouched.
No effect on equal lengths. Reject a short prefix account at the existing
entry check. Honor rollback, branch order and the terminal CPI restriction.
Restrict to checked entry code on writable owned prefix or grow layouts with no group
loops or outstanding loans. Earlier readers must reject the capability.
Reject unsupported proof paths and include the external call in profiling.

The frozen migration in percolator-rootbit/LEDGER.md had three failures.
Existing store64 only writes declared opaque regions. Naming a dummy
constant-sized trailing region would reject canonical accounts or leave
bytes uncleared. Avoid assuming a particular account size. Independently
test a journal with revision and sequence fields and a sensor buffer.

## Implementation and independent checks

Typed analysis records one write on the account and a source position. It
disallows this call from functions, loop bodies and record loans, before a
later ordered PDA check and on fixed or read-only layouts. Physical
lowering emits one checked RB 7.0 record with bit 7 (128). The reader checks
its arity and capability and requires the checked marker. The compiler also
checks the physical account permissions, placement and operation ordering.
A reader from ec7d576 rejected an actual new program with unsupported IR
capabilities. Proof generation rejects the operation until its range effect
can be represented.

On sBPF, normal account parsing has already checked the minimum length,
writability and owner. The emitter subtracts the fixed byte length, skips the
call on equality, and calls sol_memset_ with the trailing destination, zero
and the byte count. This preserves the allocated length and ABI padding.
The cached input register is restored after the syscall. The static profile
marks this as an external cost. Callers of enforce_budget must account for
the external charge. The general operation does not inspect account names,
application constants or a digest.

Use the [Solana memory API](https://docs.rs/solana-program-memory/latest/src/solana_program_memory/lib.rs.html)
and the [sBPF symbol table](https://bpf.wtf/sol-0x04-syscalls) for the call
signature and symbol. The executable tests exercise the actual runtime.

    python -B -m unittest discover -s tests -p test_zero_tail.py -v

Four tests passed, including 62 signed local LiteSVM transactions. A journal
preserves the suffix for an existing entry and clears it for a fresh one. A
sensor overwrites the fifth account's trailing samples while retaining a
signed reading and updating a wide accumulator. Both run with optimization
on and off, at suffix lengths 0, 1, 7, 8, 9, 35, 257, 10240 and 65537.
Tests also cover missing writability, wrong owner, short input and a
post-clear failure restoring every byte. Additional controls cover invalid
physical records, analysis, verification rejection, a callee before the
operation and mandatory external budget accounting. The runtime_data, IR,
ordered validation and record view unit suites also passed (29 tests).
These results are local regression evidence. Large suffixes can still
exhaust a transaction's compute budget.
