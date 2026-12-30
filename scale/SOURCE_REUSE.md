# Reuse surviving sources of private words

For a checked statement such as `vault.supply = vault.supply + minted`, preserve
the order of all checks, the selected account, the exact result, the first
failure and rollback. A later use of a saved intermediate must see the original
value even if registers were reused in the meantime. The same applies to a
weighted payout with a different number and width of operands.

No source change is needed. Compare the integrated frame-register profile with
the same profile plus `source_reuse=True`. Leave both options off by default.
The frame allocator needs a free register for each promoted word. With all
temporaries in use, the register that supplied a store may still hold its value.

## Conditions

1. Work on the residual code after frame allocation and copy coalescing.
   Use the existing straight-line regions. Start with no frame facts at each
   entry. With source reuse enabled, treat saved account bases as region
   boundaries throughout promotion, copy coalescing and forwarding.
   Exclude protected sections, loop latches, calls,
   indirect memory accesses and partial word accesses. A conditional exit
   to a literal error epilogue cannot observe a private spill.
2. Give every definition a fresh identity unless a full-width copy, an
   aligned store or an aligned reload establishes equality. Only r0 and
   r2 through r5 may supply a replacement. A redefinition invalidates the
   old register identity. Writing the slot replaces its previous identity.
3. Replace a reload only while an identical value is still available.
   Recompute whole-handler liveness before removing any contributing store.
   An unforwarded read on any later path keeps its store. Reuse the existing
   copy coalescer on the replacements and relocate metadata once. Keep the
   original code if there is no instruction saving.

## Evidence

In GitHub Actions run `python -B -m unittest -v test_source_reuse` with
`PYTHONPATH="$PWD:$PWD/tests"` and the pinned VM dependencies. The generated
machine blocks use an independent integer recurrence with early and late
errors, overlapping live values and two pressure settings. These are
interpreter observations. The separate signed LiteSVM comparisons use the
vault and payout fixtures, including deliberately incorrect stores. Compare
receipt data and every transaction's CU, keeping signed results separate
from interpreter costs. Recheck the integrated matrix and linked programs
on the same commit. These checks cover selected executions and assume the
compiler's normal frame and error conventions.
