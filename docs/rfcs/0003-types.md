# RFC 0003 • Types, representation and borrowing

Draft for review. Depends on 0002.

## Proposed core

Begin with bool, unsigned 8/16/32/64/128-bit integers, 32-byte Pubkey, fixed arrays, named records, explicit tagged enums and bounded views. Option and Result are tagged variants. Local helpers take values or scoped references. Public inputs cannot contain pointers, references or signer capabilities encoded as user bytes.

- Unsigned arithmetic is checked at the result width. Reject underflow, overflow, division by zero, shift counts outside the width and narrowing that loses information. Require explicit cross-width conversions. Decide left-shift overflow policy before accepting shifts.
- Decode packed little-endian fields in declaration order in the native profile. Only 0 and 1 decode as bool. Reject unknown tags. Every dynamic length needs a declared maximum and checked bounds before allocation or slicing. Check offset plus length without machine wraparound.
- Specify discriminator, field order, tag width and version per persistent layout. Changing a persistent type requires a migration or a distinct version. Never infer type identity from size. Do not use the compiler host's struct layout as the ABI.
- Local values are copies. Views borrow backing storage. Multiple shared views may coexist. An exclusive view excludes all other live views of that backing account. Begin with account-wide exclusion, even for disjoint fields. No reference escapes its scope.

## Effects on lifetime

Model a decoded view with a backing identity and a generation. A CPI with writable access, resize or owner change invalidates outstanding typed views of the affected account. End borrows before performing the effect. Reacquire using fresh length, owner and decoding checks. A snapshot remains a historical value. It cannot authorize a new operation by itself.

A stricter alternative bans all borrowing around calls. A finer alternative tracks individual byte ranges. Prefer account-level invalidation until examples show unacceptable false positives.

## Acceptance examples

Reject a slice whose start plus length overflows, a bool encoded as 2, two mutable roles sharing a key, a returned reference to temporary input, and a view reused after resize. Permit two read-only aliases and a fresh borrow after successful revalidation. Test across helper boundaries and inside a bounded loop.

Open questions: fixed enum payload padding, maximum frame budgets and an explicit migration policy for legacy account layouts.
