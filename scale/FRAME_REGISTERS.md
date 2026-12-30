# Keep short-lived private values in registers

## Behavior

The existing expression `let minted:u128 = mul_div_floor(amount, vault.supply, vault.cash)`
must keep the same floor, checked overflow and division-by-zero semantics.
The same applies to ordinary checked scalar expressions. Preserve every
guard in order, first error and instruction index, committed state, fee,
calls and rollback. An optimizable intermediate is a private aligned word
stored and reloaded inside one straight-line region. The #111 reserve
image contains 614 direct frame loads and 508 stores. Some appear between
the two halves of one product. The goal is to keep such words in unused
registers without adding instructions to any path.

No syntax or ABI changes. Only the experimental `frame_registers=True`
backend option is in scope. Build from the same IR with the same arithmetic
and layout options. The decision must be independent of the program and
of benchmark inputs.

## Acceptance

Compare against #111 on the 49 standalone programs, the two small
transfer fixtures, the checked ratio fixtures and the reserve histories.
Also exercise deposits with share issuance and weighted payouts, including
prior writes and late rejection, against independent integer/state models.
Require unchanged receipts, no ELF or per-transaction CU increases and a
reduction of static and dynamic frame operations on the reserve program.
Keep the option off by default.

## What makes a rewrite valid

* Start after allocation, layout and literal compaction. Compute register and
  frame liveness over the original branches and back edges. Only intact reads
  marked by the compiler as input accesses exclude the frame. An unknown
  instruction or call can observe every register and every frame byte.
* Restrict each interval to aligned direct frame words within one region.
  A branch target, unsafe access, protected write, loop latch or call ends
  the region. Conditional exits to the compiler's literal error handlers
  cannot observe any private temporary.
* A store and its following reloads can use a scratch register if the slot
  is dead after the last reload. The scratch register must be dead on entry
  and unused and unreserved throughout that interval. The first pass only
  replaces instructions one for one. Overlapping saves reserve different
  registers.
* Eliminate a copy by renaming the destination until it dies, preserving
  the source when it is still live. Alternatively retarget an independent
  producer if the source dies at the copy and the destination is unused
  throughout. Apply disjoint edits and recompute liveness between rounds.
  Remap source sections, labels and loop metadata together.

The pass does not change the allocated frame size. Removing a static memory
instruction and reducing executed accesses are separate measurements. This
argument assumes the checked compiler's ABI and ordinary literal error exits.
It is not a proof of arbitrary linked programs.
