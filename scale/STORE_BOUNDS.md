# Reusing a checked index for a fixed write

## Expected behavior

Keep the existing source language. In this entry a slot at or above 32
must fail with error 13 before addition. A valid slot whose addition
overflows must still fail with error 11. A late error must undo earlier
writes under the same VM transaction rules. A successful update changes
only the selected counter. Preserve the order of all effects.

~~~text
program counters
checked integers
record Row timestamp:u64 count:u64
input tag:u8 slot:u64 amount:u64
account book mut owned revision:u8 rows:opaque512
view mut row = book.rows[slot] as Row
    row.count = row.count + amount
endview
accept
~~~

On the signed baseline `36daddaa` the first comparison limits the
unsigned index. The physical word store still checks that its offset is
at most 504. Since 31 × 16 + 8 = 504, that second branch cannot be taken
if the original index and its arithmetic reach the store unchanged.

For an opt-in checked build, eliminate only a redundant fixed word
comparison. Prove the fact after register allocation and check it again
on the supplied linked image. Lose the fact on an alternate entry,
call, unknown instruction, interfering write or unproved arithmetic.
Preserve the original guard for unbounded offsets and runtime-sized
suffixes. Keep default builds byte-identical.

Compare signed executions with a separately specified byte model.
Vary table capacity independently of the number of operations. Measure
ELF bytes, successful and rejected CU, and rollback across instructions.

## Using the experiment

For a linked program built with `rb.dispatch.bundle`, pass the exact
recipe and actual image to the checker. This example uses a test fixture.
Run with the repository root and `tests` on the Python path.

~~~python
from rb.dispatch import bundle
from test_fixed_record_vm import routes
from tools.check_bundle import check_bundle

entries = routes(4096)
options = dict(decode_first=True, typed_ranges=True, register_alloc=True,
               store_bounds=True)
image = bundle(entries, **options)
report = check_bundle(entries, image, fixed_regions=True, records=True, **options)
for handler in report["handlers"]:
    for site in handler["sites"]:
        print(site["pc"], site.get("proof"))
~~~

The option requires typed ranges. Verification requires fixed word
checks. Request `records=True` as well to check the
[member assignment](FIXED_RECORD_FRAMES.md). A removed test reports
`guard=None`, the pointer construction PC and a proof giving the
surviving comparison PC, its exclusive limit, the immediate arithmetic
and the largest possible offset. A retained test still has its guard PC.

## Evidence required

1. Tag only the exact unsigned window comparison emitted for a fixed,
   writable, owned opaque field. Ignore rewritten candidates. After
   register allocation, carry an upper bound from a strict unsigned
   comparison with a positive immediate and an error 13 exit. A prior
   aligned load also binds that private slot when there is no other
   entrance to the comparison.
2. Track r2, aligned full-word spills and reloads. Bound each nonnegative
   immediate addition and multiplication in unsigned 64 bits. Require
   the upper bound to fit the entire eight-byte window. A partial write,
   unrecognized account write, unknown operation, call or join discards
   the facts. A [previously proved fixed write](CONSECUTIVE_STORES.md)
   can preserve a private offset copy.
   An intervening branch can only continue through the fallthrough of a
   recognized error exit. Compaction remaps labels, sections and loop
   latches. The original index comparison stays in the loop.
3. In the linked verifier, start at the actual pointer construction.
   Trace the required register and stack definitions backwards, checking
   all incoming edges and error exits. For every index on the surviving
   path Z3 checks each intermediate and the final window. Apply the
   original word frame theorem with the now-proven threshold. The
   verifier consumes no compiler range facts. It still relies on the
   existing site markers, the link recipe and the verified local
   account and scalar assumptions.

The first checker treated an application comparison against error 81
as the index guard. Review also found a mismatch when the application
selected a two-slot error constant. The checker now distinguishes the
index exit from other error paths. The compiler conservatively stops
at an intervening wide error exit. Test both register policies, exact
fits and one-byte overruns, joins, alternate entrances, overflowing
intermediates and unrelated failures. Runtime suffixes, outlining and
native leaf handlers retain their earlier store checks.

## Results on signed local transactions

Install the pinned solver and VM, then run from the repository root.

~~~sh
PYTHONPATH=tests python -B -m unittest test_store_proof test_store_fallback test_proven_store_vm test_store_batch
PYTHONPATH=tests python -B -m test_proven_store_vm
PYTHONPATH=tests python -B -m test_store_batch
~~~

The two programs in the first image update distance and weather status.
The table shows the register allocation profile. Arrows compare the
same recipe with `store_bounds` off and on.

| Image | ELF bytes | One update, CU | Late rollback, CU |
| --- | ---: | ---: | ---: |
| Distance and status | 1,776 → 1,760 | 85 → 84 and 100 → 99 | 185 → 183 |
| Cue sheet with i128 and u128 | 2,672 → 2,664 | 252 → 251 | 320 → 319 |
| Counter loop | 1,120 → 1,112 | 101 → 100 | 35,066 → 34,066 |

At 2, 1,923, 2,042 and 4,096 rows, the first image loses two static
comparisons. Eight distance updates in eight instructions cost 680 → 672
CU and eight status updates 800 → 792 CU. First-invalid indices still
cost 60 and 61 CU respectively. At 2 and 4,096 rows the wide image saves
one comparison out of seven stores. The other six keep their guards.
The proven store is the first u64 assignment. No speedup in wide
arithmetic is claimed. Without register allocation the first image
measures 1,944 → 1,928 bytes and the wide image 2,888 → 2,880 bytes.

The counter loop has one instruction per transaction. Each row belongs
to the same account. The source caps work at 1,001 iterations.

| Rows touched or attempted | Capacity | Result | CU before | CU after |
| ---: | --- | --- | ---: | ---: |
| 0 | both | Success | 64 | 64 |
| 1 | both | Success | 101 | 100 |
| 8 | both | Success | 346 | 338 |
| 1,000 | both | Success | 35,066 | 34,066 |
| 1,000 | both | Late error 81 | 35,066 | 34,066 |
| 1,001 | 1,000 | Error 13 on the last row | 35,067 | 34,067 |
| 1,001 | 4,096 | Success | 35,101 | 34,100 |

Across the 152 paired direct and wide cases and 12 paired loop cases,
the byte models check successful state, failure codes, fees and rollback.
The matrix publishes `store-bounds.jsonl` and `store-batch.jsonl` on
each push and PR. The existing 50-program comparison still measures its
original profiles. It cannot establish a speedup for this optional pass.
These observations assume enough compute for both executions. A budget
between their costs can change the transaction outcome. There is no
equivalence claim for exhaustion, arbitrary program logic or deployment.
