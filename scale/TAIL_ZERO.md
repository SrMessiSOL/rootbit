# An exact contiguous clear in a bounded loop

A history ledger and a buffered meter need to retire a range without
changing adjacent records. Compute the start once, then clear exactly
the specified number of consecutive words. Never use a program name or
layout-specific constant as a condition.

~~~text
for i in 0..12
    store64(tail(ledger), offset + i * 8, 0)
done
~~~

Under `typed_ranges=True, tail_zero=True` consider only this exact loop
or its zero-based counterpart, outside nested loops, grouped accounts
and lookups. The count must be static. The stride is eight, the value
is a literal zero and the offset is a stable input or local. Exclude
aliases and extra statements. The ordinary loop checks each store.
The optional lowering takes one span bound and emits contiguous stores
for short spans or the existing zero-fill syscall for longer spans.
Keep original code if these conditions cannot be established.

For body length L, prefix H, initial offset O and count N, the necessary
and sufficient condition for all stores is L >= H + 8N and
O <= L - (H + 8N). Require the first inequality before subtracting.
At the first iteration the multiplication and addition cannot overflow.
At subsequent iterations the preceding successful store implies
O + 8i <= L - H, so the next address calculation cannot overflow before
an out-of-range store. Both paths therefore reject with error 13, even
at the largest unsigned offset. On a short span the new path rejects
before making any transient writes. The original may clear some words
before rejection and VM rollback. Compare observable transaction state
and first errors with sufficient compute. There are no intervening
reads of those bytes, calls, logs or other effects. This is not a claim
about transient memory or identical behavior under compute exhaustion.

Check the linked guards and both failure exits, the start displacement,
each zero store or exact zero-fill syscall and any input pointer reload.
Prove the affected interval for arbitrary offset and length under the
usual disjoint, validated account and pointer assumptions. Test first
and last placements, rejected ranges, unchanged neighbors, later
rollback and capacity independent of work. Keep the original dynamic
site inventory and add the number of words and physical write PCs.

### Lifetime of the old loop's private words

The entry of a matched loop always initializes a fresh private index,
a stride temporary and possibly one sum temporary before any account
load. All live outer locals occupy words within the saved frame. The
removed temporaries would start strictly below it. Keep those precise
lifetime boundaries in register allocation, using the remapped entry
section. Otherwise a conservative indirect read can keep a dead store
alive in an earlier condition, even for callers that never take the
clear branch. The offset operand itself remains live and is evaluated
at the original entry. No register or account bytes are marked dead.

## Local LiteSVM observations

Run `PYTHONPATH=tests python -m unittest test_tail_zero`. The typed
profile sets `typed_ranges`, `register_alloc` and `word_proofs`.
These signed examples use offset zero and no other transactions.

| Case | Unoptimized | Typed | Typed + tail_zero |
| --- | ---: | ---: | ---: |
| Ledger ELF bytes | 960 | 800 | 712 |
| Ledger CU for 12 words, 104 or 1040 bytes | 467 | 375 | 58 |
| Ledger CU with only the header, error 13 | 60 | 53 | 39 |
| Buffered meter ELF bytes | 1064 | 928 | 808 |
| Buffered meter CU for 1000 words, 8016 or 8032 bytes | 26062 | 23053 | 95 |

In a separate two-branch program, folding a six-word clear reduces
193 CU to 68 CU. The other branch keeps its checked subtraction and
its original 449 CU. Both transactions retain the same observed
result, including bytes outside the targeted band.

Direct stores use the short template for up to 16 words with encodable
displacements. Larger spans use the existing zero-fill syscall. The
syscall cost can vary with span size. The same span in a larger account
does not require scanning the rest of that account.
