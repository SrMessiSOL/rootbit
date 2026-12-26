# Closing a runtime-sized account

## Expected behavior

An archive stores the librarian's public key in a page header. Only that
signer may retire the page. Require two distinct writable program-owned
accounts and a distinct signer. Compare all 32 bytes of the stored key
against the signer's key. The application checks the account kind, the
intended archive and its own retirement policy.

Check the full lamport sum for overflow before changing either balance.
On success transfer the entire page balance including any rent reserve,
clear every byte of the runtime data, then set the serialized length to
zero. Preserve both owners, all other metadata, padding and destination
data. Conservation holds across the pair of balance stores. Each individual
store must remain inside its specified word. Solana rolls back a failed
transaction, including earlier application writes and interrupted clears.

~~~text
program retire
checked integers
account librarian signer
account archive mut owned kind:u8
account page mut owned prefix kind:u8 authority:pubkey home:pubkey
require page.kind == 1
require archive.kind == 2
require page.home == archive.key
close_owned(page, archive, librarian, page.authority)
accept
~~~

## Decision

The existing close and close_pda forms require a fixed layout of at most
4096 bytes, clear the owner and require a state signature or local PDA.
Keep those contracts. A suffix clear leaves the header and length live.
A separate transfer cannot establish that a stored authority signed.
Use one checked terminal operation with a named source pubkey field.
Reject metadata, other accounts' fields, user-supplied offsets and keys,
an incomplete prefix, growth of the source, previous writes to it, and
closure inside branches, loans or loops. Allow prior application writes
to the destination. Reject other balance effects and CPI in that entry.
Whole-program proof modes must reject this operation.

Zero lamports and zero length describe the result of the instruction.
The runtime decides whether to purge the account after the transaction.
This operation gives no guarantee against later funding or reinitialization.

## Checked instruction and frame

The [7.1 reader](../VERSIONING.md) requires the explicit close capability.
The statement has four interned symbols for the source, recipient, signer
and field. The entry type checker and physical compiler each enforce the
role, lifetime and authority restrictions. The compiler conservatively
rejects a previous indexed assignment that references the source anywhere
in its destination expression. ABI parsing rejects duplicate full accounts.

Keep the effect contiguous through outlining. Repeat the owner, permission
and minimum-length guards locally so the word checker can inspect them at
the point of use. This adds code and CU. Dropping those checks would require
a proof that the original entry checks dominate this site and stay valid.
The checked sequence compares both owners to the program ID and the
authority to the signer in four 64-bit comparisons per key. A mismatch
returns error 9. Application checks can require the same equality earlier
to establish error precedence. An unsigned overflow returns error 11.

The standalone and linked frame checkers independently reconstruct the
named field offset from a packed declaration, inspect the linked words,
check all guard exits, reject direct entry into the middle of the effect
and check each pointer reload across the clear syscall. For each reached
site Z3 checks the carry predicate on arbitrary balances and conservation
after both stores. Crediting the recipient precedes debiting the source.
No external call or branch intervenes. Only that pair conserves lamports.
The clear writes the entire data region including the header. The final
store zeros its length. A witness byte checks the frame of each effect.
The report gives the three store PCs in execution order and the clear PC
separately. Missing sites, unsupported layouts and unknown proof results
fail the check.

The proof assumes correctly parsed disjoint ABI records, live register
and stack pointers, the loaded program ID, valid account lengths, the
Solana memset contract and transaction rollback. It does not prove the
entry parser, all earlier statements, application policy, rent rules,
account deletion, execution cost or reachability. The independent offset
reader handles packed scalar, pubkey, opaque and expanded record fields.
The field used for authority and the permitted recipient remain application
decisions. No administrative fallback, multisig, owner reassignment or
implicit resizing is included.

## Reproduction

~~~sh
python -B -m unittest discover -s tests -p 'test_dynamic_close.py'
python -B -m unittest discover -s tests -p 'test_*frames.py'
python -B -m unittest discover -s tests -p 'test_ir*.py'
~~~

The [two fixtures](../tests/test_dynamic_close.py) exercise a library page
and an admission ticket. The ticket places all three pointers on the
stack, includes a 4097-byte opaque stub and updates the box office before
closure. A separate mixed case clears a destination suffix and writes a
record before retiring the page. Controls corrupt authority selection,
field order, arithmetic, store offsets, call operands and control flow.

Local signed LiteSVM tests ran 84 transactions across the two fixtures
and both optimization settings. Of those, 28 committed and 56 rolled
back. Tests use a rent-exempt balance plus 17 lamports. They check the
largest representable sum and one beyond, an authority mismatch in each
word, read-only accounts, foreign owners, duplicate roles, truncated
headers, the measured successful CU count minus one and later re-funding
in the same transaction. Re-funding exposed an empty account with the
program owner intact. The VM cannot observe erased bytes behind length
zero. The physical clear is checked in the machine words.

| Fixture | Optimization | ELF bytes | CU with empty suffix | CU with 65,537-byte suffix |
| --- | --- | ---: | ---: | ---: |
| Library | On | 1552 | 161 | 413 |
| Library | Off | 1544 | 160 | 412 |
| Box office | On | 1848 | 211 | 473 |
| Box office | Off | 1864 | 213 | 475 |

The optimized library fixture cost one extra instruction in this sample.
These observations supply no general performance guarantee.
