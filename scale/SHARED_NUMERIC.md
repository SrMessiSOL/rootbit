# Numeric reads in a shared region

The same checked array read appears in two directions of a transfer.
Sharing the surrounding arithmetic must retain both callers' account
bases, frame boundaries and first rejection. The previous certificate
required a contiguous copy in the handler. It rejected the 6,632-byte
image. Keep that rejection for an incomplete guard, a changed base, a
call to an unknown entry, a helper with further calls, or a frame whose
rebasing cannot be established. Accept a whole local access in a shared
leaf with a proved frame origin only after checking every caller, entry,
guard, physical stride, load, spill and rejection. Cost eligibility still
depends on per-case CU. Verification by itself cannot authorize a slower
build.

## Decision

The [linked replay](../tests/test_layout_choice.py) covers the same read
at both call sites. It also changes the call, frame origin, bounds check
and load in separate copies of the ELF. The checker rejects each change.
The strict [layout policy](LAYOUT_CHOICE.md) keeps the 6,808-byte inline
image. Sharing saves 176 bytes but increases aggregate compute from 7,260
to 7,820 CU and makes 11 of 30 transactions slower. The extended
[caller frame checks](SHARED_CALLS.md) handle constant displacements
and indirect base reloads. A [nested suffix](NESTED_CALLS.md) can
preserve its parent frame. Accesses split across regions still require
a different proof.
