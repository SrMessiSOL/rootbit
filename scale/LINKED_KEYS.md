# Linked key bounds

## Contract before implementation

An executable can contain multiple selectors per handler, direct key reads and
writes, a bounded exclusion scan, dynamic suffix writes and shared functions.
Checking a separate compilation of one handler cannot certify the instructions
that a caller will execute. Given the dispatch recipe and the delivered ELF,
check every declared key operation in its final location, exactly once per
physical handler. Preserve the existing suffix write obligations.

Require the original span, stride, four word operations, loop bound, error
destination and correct exits. Reject an incomplete location map, an incoming
edge into the middle of a protected operation, an unsupported shape or a
different final image. Exercise unrelated applications, shared and unshared
functions, selector aliases and changed instruction bytes. A program without
any supported site cannot pass by vacuity.

The checker may rely on the declared account layout and entry checks. It must
report its scope. Proving a local indexed access under these premises does
not justify removing a guard for an arbitrary input or claiming memory safety
for arbitrary loads, CPI effects or the complete protocol.

## Scalar read contract

For a checked account load of 1, 2, 4 or 8 bytes, prove the final machine
sequence safe for **any** unsigned offset. Require the correct account base,
the length guard before subtraction and the offset guard before addition.
For a constant within the guaranteed prefix, require the exact displacement.
Include a read-only handler, looped reads and loads in a token program.
Reject missing or split reads even when all writes pass. Report these
obligations separately and make the extended check explicit.

## Replay and limits

Use `check_bundle(routes, image, reads=True, **link_options)` from
`tools.check_bundle`. The recipe, including handler-specific status maps,
must reproduce the supplied image byte for byte. The checker reports
physical PCs for suffix writes, indexed keys, scalar reads and direct
calls. It checks cross-region edges against procedure entries recorded
before call relocation. Wide arithmetic shares a local error region.
Two selectors may route to one physical handler. Section indices, rather
than source instruction counts, locate the retained intervals. Split or
missing intervals fail. Long dispatch, shared native functions and
outlined arithmetic are covered by [altered-image tests](../tests/test_linked_keys.py).

The original checked scan reloaded the loop index, checked capacity,
multiplied by 32 and added the base on every iteration. With typed ranges
enabled, a single read-only exclusion over a fixed key array can instead
advance a pointer. The count guard establishes the premise before the first
read. The loop cannot modify the keys, the pointer moves by one element
and the declared limit fits the array. The direct slot guard stays in
place because a caller can supply a different slot. Single-trip checked
scans keep the existing lowering. Unknown shapes keep the compiler's
general path and the verifier rejects unsupported proofs.

Run `python -B -m scale.collections.linked`. The same signed lending desk
cases run with only scan selection changed. CI saves both ELF digests,
linked sites and every CU count in `linked-keys.json`.

| Measure | Counter | Pointer |
|---|---:|---:|
| ELF bytes | 1,720 | 1,664 |
| Empty prefix CU | 137 | 137 |
| Append to last available slot CU | 258 | 197 |
| Reject a duplicate in slot six CU | 207 | 149 |
| Late suffix rejection at byte 57 CU | 147 | 140 |

All eight accepted and nine rejected transactions matched the expected
account bytes and first error, including rollback after a key update.
Two unrelated controls use [treasury payments](CPI_ROLES.md) and a sensor
registry after shared calibration. [Staking](collections/DEVNET.md) still
uses its original standalone lowering.

The scalar pass covers checked `load8`, `load16`, `load32` and `load64`
lowered to individual entry temporaries. It checks the displacement for
a direct prefix access or proves the runtime bounds for any u64 offset.
Omitting `reads=True` reports null for this inventory. These are local
proofs assuming validated account bases, declared layouts, the compiler's
IR and the VM memory model. Arbitrary numeric indexing, provenance of all
registers, syscall behavior, CPI effects, global invariants and behavior
under every CU limit are outside this proof.

Two checks timed out intermittently when the solver received all four
independent word updates in one query. The checker now asks for a
counterexample to each claim separately under the same domain and still
rejects an unknown result.
