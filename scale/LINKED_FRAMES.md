# Memory frames after linking

## Expected behavior

A checked word store or suffix clear must keep its bounds, saved pointer,
destination and error exits in the exact executable a user will run. Each
lowered IR effect must map to one retained site, even for repeated stores.
A call or branch outside that statement must never target its interior.
Test with repeated selectors, outlined code and changed final bytes. Keep
the ordinary bundle API and execution costs stable.

## Decision

A standalone digest cannot establish this property. The linker can normalize
predicates, move bodies, rebase branches and share code. Use the actual
dispatch compilation and carry a map of retained instructions through
outlining. Check the final machine words and all incoming direct edges.
Decline a proof if a write is split, removed or moved into an outlined
procedure. Compare the traced image with the caller's ordinary linked binary.
No special handling of a program name, selector or account layout is needed.

The [outliner](VERIFIED_OUTLINING.md) preserves entire dynamic write
intervals in each caller before selecting shared regions. The checker
continues to reject split or missing instructions independently.

## Reproduction

Use the source texts after includes and the same dispatch options as the
ordinary compiler. The supplied image is mandatory.

~~~python
from rb.dispatch import bundle
from tools.check_bundle import check_bundle

image = bundle(routes, **options)
report = check_bundle(routes, image, records=True, **options)
~~~

The report lists the selector set of each handler, IR digest, relocated
sites and optionally the [member assignments](RECORD_FRAMES.md) using
the precise typed lowering selected by dispatch. A second build with
tracing enabled must be byte-identical. The [independent irrigation
tests](../tests/test_bundle_frames.py) change instructions and branch
destinations in the supplied ELF and exercise arity, reused handlers and
code sharing. The compiler retains its previous output when tracing is off.

This proves local [write frames](WRITE_FRAMES.md) assuming valid account
setup, retained source and IR correspondence, scalar evaluation and
helper semantics. The checker verifies direct targets cannot enter a site
partway. It does not prove selector policy, all possible control flow,
which branch runs or whole-program equivalence. An unsupported layout or
a valid optimization that splits a frame can cause a conservative failure.
