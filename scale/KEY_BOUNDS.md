# Local bounds for fixed public-key arrays

## Contract before implementation

Keep ordinary Rootbit expressions such as `team.members[i] = member.key`,
`require team.members[i] == member.key` and a counted loop requiring
`team.members[k] != member.key`. Do not change their executable or error
behavior to make verification easier. Check standalone machine words
against the declared fixed layout. A direct selection must reject every
unsigned index outside the array before scaling it or accessing an element.
For every permitted index each reached access must fit the selected 32
bytes. No intermediate address may wrap. For each store, every byte
outside that individual word must be unchanged.

A read-only exclusion loop must reject a count above its limit and exit
without reading any key for zero. Every comparison must stay within the
prefix, check the four corresponding words in order and fail on a duplicate.
A continuing step advances one key and strictly decreases the remaining
length. Even a scan of a full array may never read one element past it.

The existing dynamic frame checks cover tail stores and clears. They do
not recognize these accesses or establish loop termination. Add an
independent, opt-in local checker. Preserve all runtime bounds for
unconstrained inputs. Keep whole-program proof mode closed. Reject
missing sites, unknown templates, bypasses into a checked interval,
unproved obligations and timeouts. Test two unrelated uses, mutated
machine words and both valid and invalid lengths.

## Reproduce

Use a trusted source in a development checkout with the pinned Z3 solver.
The checker enables native loops. Pass `--no-optimize` to check the
counter-based lowering. The default uses distinct errors. To reproduce
the staking pilot with compact errors run

~~~sh
python -I tools/check_keys.py scale/collections/staking.root --compact-errors
python -B -m unittest discover -s tests -p test_key_bounds.py
~~~

The report gives the IR and ELF digests, field offset within account data,
capacity, loop limit and instruction positions. In the 32-position staking
case it checks the prefix exclusion, key insertion and owner comparison.
These cover eight indexed loads and four indexed stores in the optimized
image. The test compares the digest with the benchmark's own build. An
independent film credits program exercises a seven-entry array after a
one-byte header with a six-entry scan limit. Its checked and ordinary
integer versions also run with optimization disabled. Tests change only
the final machine bytes for guards, offsets, exits, loop steps, back
edges and jumps into the middle of an operation.

## Local argument

For each lowered key operation the checker decodes the final standalone
executable, reconstructs the account span from the IR fields and matches
exact control flow, stride, operand registers, displacements and error
returns. It rejects missing sections and direct branches or calls that
enter the middle of a site. Only the two recognized read-only prefix
templates qualify. A pointer loop hoists one invariant comparison word.
A counter loop stores its private index and checks the array bound again.
In both cases the exit on zero precedes any key loads. Any unequal word
advances one position. Equality of all four words selects the failure exit.

Z3 checks that a valid selection stays within the array, including the
last byte of its last word. Each store updates eight bytes of an arbitrary
incoming memory. A witness at any address outside that word must retain
its original value. For a scan, let `n` denote the captured length and
`k` the number of preceding mismatches. A nonempty accepted count gives
`0 <= k < n <= limit <= capacity` initially at zero. The checker proves
the next pointer equals the base plus `32 * (k + 1)`, the back edge is
taken exactly when `k + 1 < n` on continuation, and `n - k` decreases.
All live scaled offsets, pointers and increments must fit unsigned 64-bit
registers. Solver checks include witnesses for both outcomes of the bound,
an empty prefix and a last iteration. A one-step argument establishes the
induction without unrolling for each possible capacity.

The counter loop's per-iteration bounds check is redundant under these
premises. Removing it changes the template. That optimization needs a
separate check on the resulting ELF and equivalent error paths. This
checker leaves executable bytes and CU unchanged.

## Limits

Assume the trusted frontend, IR, section mappings, account layout and
entry checks. Both account bases must be valid with room for their
declared spans, disjoint from the private stack and with no address
wrap. Assume valid input pointers, private loop slots and a captured
count at site entry. The proof accepts any such count. It does not
establish the snapshot's origin. The compiler and runtime still enforce
permissions, signatures, account lengths and transaction rollback.

Direct selections require a u8 or u64 input index and a fixed account
key as the other operand, with bases in account registers. Dynamic input
arrays, two dynamic operands, nested effects and general loops are
outside the recognized templates. The checker covers the reported sites
in standalone images only. Other instructions, dispatched bundles,
numeric arrays, resource limits and whole-program contracts remain
outside this argument.
