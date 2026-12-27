# Fixed arrays of public keys

## Expected behavior

A collection of public keys should have the same account layout whether
a position is selected by a literal or by an integer at runtime. Read,
compare or copy exactly 32 bytes. A key is never a number. Evaluate the
destination index before the source. Check the index before calculating
the address. Reject an out-of-range access with the existing collection
error, preserving prior errors and transaction rollback. Only an owned
writable data field or a created account can be updated. No raw pointers
or new unchecked stores should become available to the user.

For example, a roster can use `require team.members[i] == signer.key`
and `team.members[i] = next.key`. A bounded scan over a prefix may
exclude an existing key. Zero iterations must touch no elements, and
the first duplicate must return the original error. A generic scan and
direct access should also work for an unrelated inventory or pool,
including a last entry that differs only in its last byte. Preserve the
original full-scan and zero-checkpoint semantics of the pool fixture.

Measure size, CU, errors and effects on identical signed transactions.
Reject verification modes that cannot model indirect accesses. Do not
claim a whole-program proof on the basis of the runtime checks.

## Implementation and limits

The front end retains the packed field layout. A dynamic key access
uses a distinct internal operation. The backend independently checks
the owner and permissions of a write, the first field, element type,
capacity and every offset in the span before emitting address arithmetic.
It tests the unsigned index before multiplying by 32 and transferring
four words. A second indexed operand must preserve the first pointer.
A seed derived from an indexed key is snapshotted before later writes.

Fixed top-level arrays work in both the ordinary and checked integer
profiles. In the checked profile use a u8 or u64 index and bind a
computed expression to a scalar first. Key arrays with runtime lengths,
slices, push and truncate remain unsupported. Indexed access and native
loops still reject whole-program verification. No new proof of the
entire executable is claimed.

The ordinary profile's `--native-loops` policy also admits direct numeric
spans and folds complete constant-index branch families under a preceding
unconditional bound on an immutable input. The small-family cutoff is
four elements. The upper cutoff is 64. A missing case, nonuniform body,
unproven index or outer loop prevents folding. A read-only prefix
exclusion can use a pointer loop. The first comparison word is invariant.
The validated bound and 32-byte stride put each loaded word in the
declared span. A zero bound exits before dereferencing a key. Preserve
the generic lowering for larger loop limits, nested effects or spilled
base pointers. The heuristic cannot predict a program's data distribution.

The first candidate fell back to syscall-only PDA lookup on native
loops. It was smaller and more expensive. The existing fast prologue
can operate independently of loop-local facts. Pairing adjacent key
checks and forwarding loads inside basic blocks also recover short paths.
The [staking replay](collections/README.md) exercises both source spellings.
The roster tests cover input arrays, the last byte, unaligned data, two
dynamic operands, aliasing, bounds, failure order, rollback and permissions.

## Exact account counts

A decode-first dispatcher requiring an exact account list may assign
`extra_accounts` separately from `accounts`. Overlapping arities still
select an exact match. Excess means more than the largest allowed layout
for that selector and width. The option is incompatible with accepting
trailing accounts. The names `MissingRequiredSignature` and
`AccountAlreadyInitialized` preserve standard runtime statuses.
