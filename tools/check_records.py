"""Compatibility imports for source checkouts. Implementation in rb.checks.check_records."""

if __name__ == "__main__":
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rb.checks.check_records import (
    Field,
    View,
    layout,
    assignments,
    needs_fixed_reads,
    match_tree,
    prove,
    prove_range,
    guards,
    payload,
    prove_payload,
    displacement,
    typed_field,
    physical_fields,
    fixed_guard,
    physical_base,
    physical_field,
    check_records,
    inspect_records,
    main,
)


if __name__ == "__main__":
    main()
