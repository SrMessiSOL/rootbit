"""Editable fixtures for the classic token templates, independent of compiler output."""


def example(name):
    if name in ("vault", "escrow"):
        def state(value):
            return [43 if name == "vault" else 44, "@authority", value, "@custody", "@external"]

        deposit = {"args": {"tag": 1, "amount": 10}}
        withdraw = {"args": {"tag": 2, "amount": 10}}
        return {
            "keys": ["authority"], "pdas": {"state": [name, "@authority"]}, "mints": {"mint": 100},
            "tokens": {"external": ["mint", "authority", 100], "custody": ["mint", "state", 0]},
            "owned": {"state": state(0)},
            "transactions": [
                {"name": "missing authority", "calls": [dict(deposit, unsigned=["authority"])],
                 "error": [0, 3], "expect": {}},
                {"name": "rollback after deposit", "calls": [deposit, {"args": {"tag": 2, "amount": 0}}],
                 "error": [1, 13], "expect": {}},
                {"name": "deposit", "calls": [deposit], "cpi": ["spl"],
                 "expect": {"state": state(10), "external": 90, "custody": 10}},
                {"name": "withdraw", "calls": [withdraw], "cpi": ["spl"],
                 "expect": {"state": state(0), "external": 100, "custody": 0}},
            ],
        }

    def record(value):
        return [43, "@a", value, "@c", "@d"]

    # For n=10 and both reserves at 100. Values are specified independently.
    received, remaining = {"swap": (9, 100), "stake": (10, 110),
                           "repay": (10, 90), "fill": (1, 99)}[name]
    order = {"args": {"tag": 1, "n": 10, "minimum": 1}}
    invalid = {"args": {"tag": 1, "n": 0, "minimum": 1}}
    return {
        "keys": ["a"], "pdas": {"s": ["vault", "@a"]}, "mints": {"x": 200, "y": 100},
        "tokens": {"c": ["x", "s", 100], "e": ["x", "a", 100],
                   "d": ["y", "s", 100], "f": ["y", "a", 0]},
        "owned": {"s": record(100)},
        "transactions": [
            {"name": "zero amount", "calls": [invalid], "error": [0, 13], "expect": {}},
            {"name": "rollback both transfers", "calls": [order, invalid], "error": [1, 13], "expect": {}},
            {"name": "two transfers", "calls": [order], "cpi": ["spl", "spl"],
             "expect": {"c": 110, "e": 90, "d": 100 - received, "f": received, "s": record(remaining)}},
        ],
    }
