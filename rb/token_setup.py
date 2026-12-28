"""Exact, preallocated Token-2022 operations allowed between adjacent CPIs."""
import ast


def fixed_token_setup(metas, data):
    """Pinned Token-2022 setup operations on preallocated storage only.

    These instructions neither resize nor transfer ownership, nor invoke
    extension hooks. Match literal discriminants and exact wire widths.
    """
    if not all(isinstance(x, ast.Call) and isinstance(x.func, ast.Name)
               and len(x.args) == 1 and not x.keywords for x in metas + data):
        return False
    roles = tuple(x.func.id for x in metas)
    if roles == ("write",):
        layouts = (
            (39, 0, "pubkey", "pubkey"),        # metadata pointer
            (20, "u8", "pubkey", 0),           # no freeze authority
            (22,),                              # immutable owner
            (20, "u8", "pubkey", 1, "pubkey"),  # InitializeMint2
            (25, 1, "pubkey"),                  # close authority
            (26, 0, 1, "pubkey", 1, "pubkey", "u8", "u8", "u64"),
            (28, 0, "u8"),                      # default account state
            (32,),                              # non-transferable
            (33, 0, "pubkey", "u8", "u8"),      # interest bearing
            (35, "pubkey"),                     # permanent delegate
        )
    elif roles == ("write", "sign"):
        layouts = ((30, 0), (26, 5, "u8", "u8", "u64"), (28, 1, "u8"), (33, 1, "u8", "u8"))
    elif roles == ("write", "write", "sign"):
        layouts = ((14, "u64", "u8"),)          # MintToChecked
    elif roles == ("write", "read"):
        layouts = ((18, "pubkey"),)            # InitializeAccount3
    else:
        return False
    return any(len(data) == len(layout) and all(
        ast.unparse(x) == f"u8({field})" if isinstance(field, int)
        else x.func.id == field for x, field in zip(data, layout))
        for layout in layouts)
