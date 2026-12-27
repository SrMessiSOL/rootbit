# Clearing a suffix after minimum-size growth

## Contract

An initializer can receive storage shorter or longer than its declared
layout. Given a writable program-owned account with a declared minimum M
and initial data length L, parse all input pointers at their original
lengths first. Existing checked growth extends short data with zeros and
retains all original bytes. The effective length is max(L, M).

    account journal mut owned grow kind:u8 seq:u64
    if journal.kind == 0
        zero_tail(journal)
    end

When executed, clear only bytes [M, max(L, M)). Keep all declared bytes,
length, neighboring accounts, metadata and input unchanged. An empty
suffix performs no syscall. Omitting the operation or taking another
branch preserves all trailing data. Failures restore the original
length and contents as part of transaction rollback. Existing ownership,
writability, placement, proof and maximum growth rules remain in force.

## Why this composition

At 6bfd0c2, prefix rejects short input. Growth alone cannot clear
undeclared bytes with bounded writes. The combined layout flags are
invalid and a checked zero_tail on grow fails in both analysis and
physical compilation. Fixed padding would invent a maximum and reject
some valid account lengths. Both ordinary prefix and successful growth
guarantee at least M bytes before a checked entry statement executes.
Reuse the existing operation, layout declarations and RB 7.0 capability.
Older compilers may decode these records but reject this combination
at compilation. No binary from a previously valid source should change.

## Evidence and limits

The typed checker accepts the composition and the physical compiler
independently checks the layout, permissions and nonempty minimum. Account
parsing already records all ABI pointers before growth. The suffix
operation continues to use the existing guarded memory syscall, cost
accounting and restrictions on loops, record views, CPI and verification.

Run `python -B -m unittest discover -s tests -p test_zero_tail.py -v`.
The growth journal tests exercise 78 signed LiteSVM transactions with
optimization on and off. They cover short, exact and long input up to
65,546 bytes, a neighboring account, an untaken branch, omitted clearing,
permission failures, and post-write rollback of original length and
bytes. Existing prefix controls still require rejection of short inputs.
The call remains optional. Growth is bounded by the existing 10,240-byte
minimum limit and can still exhaust a transaction budget.

A separate local initializer grew or retained 9,419 bytes of declared
storage and cleared dirty suffixes of 1, 7, 8, 9, 257 and 10,240 bytes.
All 36 initialization and repeat controls on those sizes matched the
reference across three market capacities. A separate ticket registry with
an 81-byte layout passed eight successful issues and eight double-issue
rollbacks. The initialization replay also had three differences outside
the suffix controls, one short-market error priority and two budget cases.
These observations do not establish general program equivalence.
