# Sharing a checked suffix across two helpers

## Behavior

Freight routes use different local unit policies and the same computation
for their zone charge. Work schedules use different start periods and
the same input lookup for weekday hours. Keep the ordinary expressions
`units % period`, `bill.zones[selected]` and `hours[selected]`. Neither
program should have to describe sBPF frames.

Four handlers can already share two functions. The existing outliner
cannot share the common suffix of those functions. An opt-in third
function should accept their unchanged inputs and original caller frame,
apply the same checks in order, export live results to the same private
slots and pass the first error through both returns. Every signed replay
must preserve committed bytes and charges, including a bad index after a
successful earlier instruction. A call chain with an unknown origin,
changed frame, bypassed guard or altered status must fail certification.
Under a strict compute budget retain the original if any case slows down.

## Opt-in choice

`bundle(..., typed_ranges=True, outline=True, nested=True)` emits a
candidate. Use `choose_layout(..., typed_ranges=True, consider_nested=True)`
with an evaluator that checks the final executable and compares receipts
before choosing a layout. Both new switches default to false. The existing
per-case allowance defaults to zero. Directly emitting a candidate bypasses
measurement, so it cannot establish CU eligibility.

The second pass considers one split per outlined procedure. It cuts before
the first branch, including a preceding word reload if present. The prefix
must be nonempty and the suffix must contain at least 48 physical slots.
Reject a branch back into the prefix. Group only exact matches including
frame offsets, exports, checks and return blocks. The static call estimate
includes both additional instructions. Each eligible parent replaces the
suffix with a relative call to a later shared entry followed immediately
by exit. There is no second pass over newly emitted calls.

Both levels keep the original frame in r1. The prefix cannot branch,
change r1 or take the address of its own frame. The inner procedure
exports results through that original pointer and returns its status in
r0. Any restored callee-saved registers are dead at the parent's exit.
The outer handler still restores the original live outputs on success.

For a shared numeric read, the linked checker compares both fragments
against each caller's original instructions and checks each physical
incoming call at both levels. All guards, branches, error targets, live
exports and the complete indexed access must reside in the inner leaf.
A second inner call, alternate entry, damaged exit or split load fails.
The checker trusts the original code generation and liveness inputs
described in [shared calls](SHARED_CALLS.md). This covers the specified
linked numeric reads only. General nested native calls and whole-program
equivalence remain open.

## Evidence

Run `PYTHONPATH=tests python -B -m test_nested_calls` with LiteSVM and
Z3. Both programs use four handlers including two policies for an input
remainder. Freight also shifts one caller frame by 16 bytes per pair.
Schedule loads its array through the saved instruction pointer.

| Program | Signed cases | Inline bytes | Shared bytes | Nested bytes | Inline CU | Shared CU | Nested CU | Worst nested increase over inline |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Freight | 28 | 7,616 | 5,184 | 3,832 | 6,346 | 6,528 | 6,588 | 17 |
| Schedule | 24 | 6,720 | 4,672 | 3,512 | 5,054 | 5,214 | 5,270 | 15 |

The additional call and return cost two CU per executed suffix. Some
transactions reach it twice. The nested layout is slower than inline for
26 freight and all 24 schedule cases. Both strict choices stay inline.
Allowances of 17 and 15 extra CU per transaction respectively select the
nested image on these samples. Those limits do not cover unseen paths
or prove equivalence under compute exhaustion.
