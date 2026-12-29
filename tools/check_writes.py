"""Compatibility imports for source checkouts. Implementation in rb.checks.check_writes."""

if __name__ == "__main__":
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rb.checks.check_writes import (
    require,
    prove_frame,
    prove_window,
    window_site,
    target,
    TracedCompiler,
    decode,
    instruction,
    account_base,
    bounds_exit,
    clear_site,
    prove_close,
    close_site,
    check_close_binding,
    scalar,
    word_site,
    finish_store,
    prove_offset,
    store_proof,
    region_site,
    check_writes,
    entrances,
    relocate_site,
    inspect_sites,
    main,
    BRANCHES,
)


if __name__ == "__main__":
    main()
