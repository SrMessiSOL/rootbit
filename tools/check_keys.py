"""Compatibility imports for source checkouts. Implementation in rb.checks.check_keys."""

if __name__ == "__main__":
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rb.checks.check_keys import (
    prove,
    uses_key,
    operands,
    Window,
    inspect_keys,
    check_keys,
    main,
)


if __name__ == "__main__":
    main()
