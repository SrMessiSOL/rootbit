# What a runtime write may change

## Contract before implementation

A frame condition specifies which bytes an operation may change. A successful
word store at tail offset O must replace exactly eight bytes, little endian,
at data offsets [H+O, H+O+8). H is the declared header length and L is the
current data length after entry checks and any growth. Require L >= H+8 and
O <= L-H-8 as unsigned values. Every other offset must take the bounds exit
before any account store. Clearing a tail must affect exactly [H,L), with
no call for an empty region. Preserve the serialized length, header, other
accounts and all bytes outside the selected interval after **each** write.
A write may preserve the previous value of any byte it replaces.

Keep the existing source forms `store64(tail(page), offset, value)`,
`zero_tail(page)` and record views. Check both halves of a wide assignment
independently. A successful first word cannot assume the second succeeded.
For a narrow member the frame is its physical eight-byte read-modify-write
window. Its bit mask needs a separate value proof.

## Decision

The existing verifier has no byte-addressed account state. Reusing a final
snapshot would miss a temporary out-of-range write followed by restoration.
Checking the arithmetic independently of the generated instructions would
miss a displaced store or a different comparison. Instead check the guard,
saved address, actual store and clear sequence in each standalone compiled
image against a common transition model. Quantify over an arbitrary incoming
memory and a witness address at every reached site, including loop bodies.
Reject missing sites, unknown instruction forms, unsolved obligations and
inputs with no dynamic write. Leave whole-program proof modes closed.

## What the checker establishes

Run from a Rootbit checkout with the pinned Z3 solver and a trusted standalone
source. Pass `--no-optimize` to check the other lowering.

~~~sh
python -I tools/check_writes.py path/to/program.root
python -B -m unittest discover -s tests -p 'test_write_frames.py'
~~~

The JSON report identifies the exact IR, ELF, account, header, lowered IR
line and instruction PC for every accepted site. The normal compiler records
section boundaries through load forwarding. The checker decodes the linked
machine words independently, recognizes only the supported local templates
and checks direct entry, guard exits, pointer spills, reloads and effects.
It checks that the two unsigned bounds failures lead to error 13. A clear
must skip the syscall on an empty suffix and use zero for every other size.
Unrecognized branches, calls in scalar expressions and changes to these
templates can cause a conservative rejection.

Z3 checks for a counterexample using arbitrary unsigned offsets, a 64-bit
word, memory and a byte address. The proof lifts the arithmetic to integers
and checks the range on every live subtraction and pointer addition. It
checks both witness classes (write and no write), then requires an unsatisfiable
negation. An unknown result or timeout fails the check. Identical decoded
templates can share the arithmetic proof. Every instruction range is still
checked separately. The frame holds for any incoming state meeting the
premises, so a later write cannot conceal an earlier failure.

## Trust boundary

Assume valid entry checks, a correct account base and header, L >= H after
growth, room for the serialized account without pointer wrap, disjoint
stack and account storage and a working VM, including the memory-fill
syscall. Aliases of one backing account see the same bytes. The compiler's
IR, site map, scalar results, account setup, helper code and non-site code
remain trusted. Offset and value are the actual register values after
successful scalar evaluation. A failed bounds guard has no account effect
at that site. Transaction rollback after earlier writes is tested in the VM.

The result concerns physical suffix writes in the named standalone ELF.
It does not prove source-level arithmetic, the intended record index, loop
reachability, arbitrary assertions, dispatch/link transformations, CU
availability or business invariants. Full verification continues to reject
these programs. The [independent controls](../tests/test_write_frames.py)
use a music score and a printing stencil. They exercise repeated stores,
signed fields, growth, loops, the maximum displacement, spilled accounts
and modified final instructions with the original source and listing.
