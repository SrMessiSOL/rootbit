# Checked assignments inside fixed byte regions

## Contract

An assignment through a mutable view of an opaque field must change only
the selected member. Keep bytes before and after the field, other rows and
other members intact. A narrow update may read eight bytes ending at the
row boundary. The read offset includes the field origin in the account.
The write offset is relative to the field. A 128-bit update must preserve
the high half until the second write. Check repeated assignments in order.

Use existing Rootbit syntax. For example, a station records one status
byte after a pair of readings.

~~~text
program weather
checked integers
record Sample low:u64 high:u64 state:u8
input tag:u8 slot:u64 mark:u8
account station mut owned code:u8 readings:opaque34 footer:u64
view mut sample = station.readings[slot] as Sample
    sample.state = mark
endview
accept
~~~

Two 17-byte rows fit the field. The last byte of the second row is at
offset 34 in account data. A successful update reads at 27, writes at
26 relative to the field and preserves the seven earlier bytes. The
footer does not license a third row. An invalid index must still reject
before the write. A later error must still roll back the transaction.

At the RC1 baseline the fixed word checker accepted a store in the
declared span, but the record checker returned no member for a fixed view.
Require a certificate for each assignment in the selected scope. Leave
raw stores at word scope. Reject an incomplete proof. Checking a build
must leave the entire executable and the cost of each transaction intact.
Vary the declared capacity separately from the number of records touched.

## Scope and decision

Use `python -B tools/check_records.py --fixed-regions path/to/program.root`
for a standalone entry. For a linked ELF pass the exact build options
to `check_bundle(routes, image, records=True, fixed_regions=True, **options)`.
The defaults still cover the original scopes. `fixed_regions=True` alone
on the bundle checker requests fixed word checks. `records=True` alone
requests [suffix member checks](RECORD_FRAMES.md). An explicit
`reads=True` is still required when using `record_bounds=True`.

The checker independently reconstructs the field origin, extent, row
stride and member offsets from the declarations. For recognized fixed
views it checks a valid literal or a captured index, its strict upper
bound and the stride product in the typed and physical IR. It handles
both compact and three-way comparisons. It matches ordered effects to
the [word checks](LARGE_RECORDS.md) on the actual ELF. A narrow merge
requires a matching checked eight-byte read after the preceding dynamic
write and before the store guard. The report gives the field-relative
row window, account origin, capacity and program counters. A raw store
remains at word scope even if it overlaps a record.

An early attempt enabled scalar read checking for every handler. That
made an unrelated read-only program pass a request that had previously
found no dynamic sites. The final implementation implicitly checks scalar
reads only in handlers with narrow fixed updates. The METERS regression
exercises both implicit and explicit read selection.

The Z3 obligations cover the selected interval for every valid index
and the bytes after each local store for every prior word and typed
value. They assume that scalar evaluation, control flow and account
binding deliver the checked operands. See the [inherited limits](RECORD_FRAMES.md#limits).
The checker does not establish dominance of the guard on every machine
path, correctness of arbitrary index expressions or equivalence of the
whole program. This verifier alone leaves runtime guards intact. The
separate [store bounds pass](STORE_BOUNDS.md) needs additional evidence
from the selected machine path. The signed rollback cases below
are observations on LiteSVM. A fixed field on a prefix or grow account
falls outside the underlying fixed word checker. Indices rewritten from
an enclosing view's member can fail the structural check. The checker
rejects unrecognized forms instead of weakening the claim.

## Reproduction and measurements

With the pinned VM and solver installed, run from the repository root.

~~~sh
PYTHONPATH=tests python -B -m unittest test_fixed_record_frames test_fixed_record_vm test_fixed_wide_vm test_record_frames test_bundle_frames test_large_records
PYTHONPATH=tests python -B -m test_fixed_record_vm
~~~

The program matrix records `fixed-records.jsonl` with all case costs.
The two-handler ELF includes an odometer updating a u64 and a weather
station updating the final byte of a 17-byte row. Capacities are 2,
1,922, 1,923, 2,041, 2,042 and 4,096 rows. Each column below is constant
over those capacities. Paired columns give odometer and weather CU.

| Register allocation | ELF bytes | One update | Eight updates | Invalid index | Late error | Second instruction fails after writing |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Off | 1,944 | 98 / 108 | 784 / 864 | 61 / 62 | 98 / 108 | 206 |
| On | 1,776 | 85 / 100 | 680 / 800 | 60 / 61 | 85 / 100 | 185 |

Each of the 12 configurations replays 16 signed transactions before and
after verification and rebuilding. The 192 pairs include 84 successes
and 108 rejections. The tests compare the executable bytes, transaction
bytes, fees and CU. A separate byte model checks both accounts, the
failing instruction and the custom error, including overflow and rollback
across handlers. The largest change from checking is zero bytes and
zero CU. Register allocation is an existing compiler option. The comparison
between the two rows measures its effect. Direct selection has constant
cost here. Performing eight updates costs eight times one update.

At the 10 MiB declaration boundary, the odometer accepts 655,359 rows
and the station 616,809. Both reject one more row. These are declaration
checks only. The largest account capacity executed here is 4,096 rows.

The separate cue sheet runs six signed transactions at each of 1, 2, 32,
1,000 and 4,096 rows. Five assignments include i128 and u128 fields and
two updates of the same byte. They map to seven stores and two reads.
The ELF stays at 2,672 bytes. First and last row updates cost 252 CU,
invalid indices 60 CU, two updates 512 CU and a late rollback 320 CU.
These 30 transactions are separate from the 192 pairs. Local replay
does not establish deployment feasibility or network costs.
