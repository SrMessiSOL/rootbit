# Keeping checked writes local during code sharing

## Contract before implementation

Two irrigation controllers share a measurement loop, then update a
runtime-sized gate and a packed log. Sharing the loop should reduce ELF
size. Each physical store must stay in its caller together with the
offset, bounds checks, saved pointer and value computation. A suffix
clear has the same rule. A later rejected update must roll back all
earlier writes. No branch may enter a write partway through.

Keep ordinary Rootbit statements and the existing dispatch option
`outline=True`. Identical statements in different programs need no
annotations. Use the final linked ELF and the existing byte and field
checks. Do not accept incomplete mappings or rely on a pre-link proof.

## Decision

The previous outliner already excluded raw account stores and calls.
It could still share a common prefix ending inside an address calculation
or a guard. The paired irrigation example reproduced this failure.

The compiler records the start and following section of every lowered
tail store and clear. Existing relocation updates the sections during
load forwarding. Before looking for matches the outliner makes every
slot in those half-open intervals unavailable. This applies to every
participant in a match and keeps shared code on either side eligible.
It costs no instructions in a standalone program. A bundle may lose a
sharing opportunity. The linker still requires a net byte saving for
each region it extracts. Existing branch, stack and call limits apply.

The [tests](../tests/test_bundle_frames.py) exercise narrow and signed
wide fields, suffix clears, direct and long dispatch, and two distinct
sources sharing a loop. With long dispatch the two irrigation handlers
occupy 6,080 bytes without outlining and 4,720 bytes with it. Run both
programs in LiteSVM with valid offsets, an invalid first write and a
valid first write followed by a rejected update. Restoring the old
matcher in a test still causes the independent checker to reject the
split write. No verifier rule was relaxed.

This is a local memory guarantee. As in the [linked checks](LINKED_FRAMES.md),
the validity of account setup, scalar evaluation and source correspondence
remain assumptions. Each call adds execution cost. Measure both size and
compute on the linked application.
