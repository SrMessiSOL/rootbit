# Fixed writes through one selected record

## Contract

For a transfer, reject an invalid row before reading its balances. A
failure crediting the destination must roll the earlier debit back. The
first error, instruction order, exact post-state and untouched neighbors
must agree with the guarded build. Keep normal Rootbit syntax.

~~~text
program move
checked integers
record Pair debit:u64 credit:u64
input tag:u8 slot:u64 amount:u64
account book signer mut owned rows:opaque32
view mut pair = book.rows[slot] as Pair
    pair.debit = pair.debit - amount
    pair.credit = pair.credit + amount
endview
accept
~~~

At `fe6f497` the first fixed store can reuse the index bound, but it
discards the bound on the saved row offset before the second write.
An account-data store cannot alias a private stack word in the VM.
Only keep a fact about the private copy across an identified fixed
write. Require the linked checker to establish the earlier store's
destination independently, recheck the entire path back to the index
guard, and prove the new window separately. Keep checks for unrecognized
writes, overwritten spills, calls, joins and unsupported arithmetic.
Never assume that a newly read account value is unchanged.

Use the existing transfer and transfer-fee models from rows 21 and 41
as independent controls. Measure the original catalog unchanged. In a
separate test, select one row from a packed table, apply the same oracle
to the selected record and check that every other byte survives. Vary
capacity independently of work. Keep the frozen Rust V16 and current
Lean Core measurements separate from both tests.

## Decision and evidence

The [optional pass](STORE_BOUNDS.md) matches the guard with the actual
account store by instruction identity after allocation. A successful
proof can carry an aligned stack copy through that store. It drops r2.
On the linked side, only earlier fixed writes already checked in the
same handler qualify. The backwards walk must still depend on a private
spill when crossing each store. It records those PCs in `prior_stores`
and proves the final offset anew. Tests remove a necessary prior frame,
overwrite a saved value, shift the second access past the field end
and update four narrow members of the same word in order.

The original transfer and fee programs each model a single set of
balances. The [packed variants](matrix/packed.py) add an explicit slot
and a dispatch byte, so their ABI and ELF differ from the original
rows. Both profiles of each variant use the same new source. Only
`store_bounds` changes. The VM checks the first and last record, the
first invalid index and the maximum unsigned index. The oracle checks
all account bytes, including neighboring records and rollback.

| Variant | Static tests removed | ELF bytes, off → on | CU saved per successful call |
| --- | ---: | ---: | ---: |
| TransferChecked, row 21 | 2 | 1,616 → 1,600 | 2 |
| Transfer fee, row 41 | 3 | 2,952 → 2,928 | 3 |

The earlier pass removed only the first test in each variant. The
incremental gain is one and two additional instructions respectively.
Both capacities, 2 and 4,096, gave the same per-call results. Of 64
signed pairs, 40 used fewer CU and 24 tied. The [mixed-width program](STORE_BOUNDS.md)
still retains six guard sites because its earlier path crosses a join.
This is a local proof under the same VM and account assumptions as the
word verifier. No result covers arbitrary control flow or CU exhaustion.

~~~sh
PYTHONPATH=tests python -B -m unittest test_consecutive_stores test_matrix_packed
python -B -m scale.matrix.packed --out ../report
~~~
