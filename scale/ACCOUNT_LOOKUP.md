# Bounded account lookup

## Expected behavior

A settlement program needs an owned quote for a stored key. An independent
equipment registry needs an owned certificate for each occupied slot. Extra
accounts may be reordered, omitted or repeated. Accept a hit only after
comparing all 32 key bytes and validating program ownership and exact layout.
Check the owner before checking length. Do not inspect the contents of an
unrelated account. A duplicate ABI entry encountered before a match fails
at the encounter. Stop at the first match, so a later duplicate cannot
invalidate an earlier result. A skipped lookup must not perform these checks.
Keep lookup views read-only, scoped, unavailable to CPI and distinct from
the set of declared fixed accounts. Any failure rolls back earlier effects.

## Source design

~~~text
account quotes remaining lookup 12
lookup q = quotes[order.asset] as Quote else 54
    require q.available > 0 else 55
endlookup
~~~

A key in a repeated record can instead use
`lookup row = rows[load_key(book, offset)] size 40 else 54`.
The offset must admit all 32 bytes before any read. A packed type describes
the fields, while the size form accepts an exact byte length and explicit
checked reads. No reference may escape its block.

The existing remaining-account feature forwards accounts to a callee.
A group loop visits each entry exactly once at top level. Neither admits
an ordered conditional search inside another bounded loop. The decoder must
find the instruction data after variable-length and duplicate records without
preempting errors from the selected handler.

## Proof obligations

The count limits each pass. A full serialized account advances by its
aligned header, data and runtime padding. A duplicate occupies eight bytes.
Only full records are dereferenced. Check every byte of the key, owner and
size before binding the pointer. The size proof then justifies a direct
constant-offset load within the declared record until the end of the scope.
Re-establish it on every lookup. Keep a dynamic offset guard, including
after an earlier successful lookup. No arithmetic optimization may assume
that two different searches selected the same account.

## Independent stateful control

Use a workshop register with two pre-existing certificates. A signing
inspector can set a certificate's remaining lifetime in days. A signing
operator can book a shift on the registered equipment only if both keys
have valid certificates. Require sufficient days on each at the time of
booking. Reverse the order of the two accounts. Revoke one certificate,
try another shift, renew it and retry. If renewal and booking occur in
the same transaction, failure on the second certificate must undo the
first instruction and any earlier booking writes. Compare each state
transition with a separate model and recheck a successful path after the
failure. The program covers the use and renewal of existing records.
Creation, clock time and network deployment are outside this exercise.

## Verification boundary

Use one unambiguous selector with `decode_first=True`, at most 32 fixed
accounts and at most 255 total. These are encoding limits. Transaction
size and runtime constraints can reduce the reachable count. The selected
record may use flat unsigned fields and public keys. A record containing
a public key must be used exclusively as a lookup layout. The byte form
can use checked offsets. Nested lookups and CPIs during a lookup are
rejected. A later CPI on fixed accounts can follow the closed scope.

The [linked checker](../tools/check_lookup.py) checks the count guard,
the serialized walk, rejection edges, the search, owner, length and
binding in the exact ELF. It excludes outside branches into the scope
and direct frame stores overlapping its pointer. With `reads=True`,
the [scalar checker](../tools/check_reads.py) tracks explicit load8
through load64 operations. Several adjacent loads can retain one base
register. Reject an alternate entry, clobber, call or unknown operation
on that short path. Tests change the binding, retained register, branch
and final memory instructions individually.

Assume valid runtime serialization, mapped and disjoint account and
frame storage, correct fixed-account and program-ID setup, and the
internal calling convention. The solver checks address arithmetic and
single-step progress. The checker trusts the IR declarations. Ordinary
field loads, arbitrary key predicates, CPI behavior and the complete
program's semantics remain outside the scalar proof. Moving a verified
region into a shared function can invalidate the proof. Reject an
unrecognized shape and retain a certified build.

## Replay

Run `python -B -m scale.collections.workshop`. The independent [workshop
model](collections/workshop.py) checked ten consecutive signed transactions
on each linked image, five commits and five rollbacks. The two settings
on the same revision yielded 2,600 bytes and 2,852 total CU for the
control, 2,440 bytes and 2,692 CU with typed ranges and register allocation.
Each of the ten cases used fewer units in that profile. The offline
checks added zero instructions. The CI matrix publishes the receipts
and both site inventories in `workshop.json`.

## Budget after a late match

The local instruction bound must include every prior missed record even
when a successful search exits before the back edge on its last pass.
Two searches of a 12-record list, both matching the final key, consumed
731 CU without syscalls. The old profiler reported an upper bound of 543.
Charge retries on entry to the loop, where they cover every exit. Retain
the inner retry cost on each repeated outer pass. A conservative upper
bound is acceptable. The correction must leave the image unchanged.
The corrected bound is 774. Signed regressions also cover capacities
1, 4, 8 and 16 with the same two-pass shape. The client interface
currently describes fixed accounts only. Supply trailing accounts in
transaction order when building an instruction.
