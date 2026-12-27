# Sharing repeated arithmetic in checked dispatch

A checked expression such as `volume * price / scale` should keep the exact
rounding, intermediate failure and register behavior at each use. An author
should not have to introduce a native function or move a write to save bytes.
The experiment belongs in the linker, with no change to source or IR.
`bundle(routes, outline=True, repeats=True)` requests a second search.
Without that request both existing profiles must remain byte stable.

The first search needs unique anchors in neighboring bodies. It misses
arithmetic repeated within a handler, including lowered two-word operations.
Reuse only identical instructions with a constant frame translation, matching
failure codes, closed control flow, non-overlapping sites and room for
every spill. Keep every physical write section in its caller. Only emit a
helper if the result including call stubs is strictly smaller. Bound search
work and preserve deterministic output. Extra calls may raise compute use.
Reject the option outside outlining.

Compare arithmetic results against independent integer calculations, replay
signed and unsigned extremes and rollback, and check unmodified linked
write traces and default bytes. Measure size and compute on fixed source
separately from changes in application coverage.

## Decision and costs

Search unused statement starts for 192, 96 and 48 instruction windows,
largest first. Each width uses one index across the eligible handlers.
Compare the entire normalized instruction tuple and all relative stack
slots. A common seed alone does not establish equality. Check branch
closure at every occurrence, including incoming edges in the same body.
Use the original spill and call emitter, exclude already selected sites
and reject any group that would grow the image or exceed its frame.
This greedy search can miss matches between statements or across a
window boundary. It does not change arithmetic lowering.

The five-stage calibration test compares truncated signed and unsigned
results with Python integers, including intermediate overflow. The
unsigned ELF falls from 11,344 to 8,752 bytes and signed from 17,392
to 11,344. A second version writes to a runtime tail and rejects a
changed store in the linked ELF.

On the unchanged V16 cycle at cd417df, the first pass alone emits
2,233,832 bytes and both passes emit 2,122,736. The same 355 write
sites, 346 record words and 238 assignments remain inspectable.
The 960 successful public transactions cost 25,772,499 CU instead of
25,463,808 (+1.21%). The replay also preserves 515 public rollbacks and
281 historical receipts. Two separately tracked budget differences
remain. This is a size option. The CU increase is the reason to keep
the previous profile available.
