from measure import *
from compare import address
from solders.pubkey import Pubkey

token = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"


def run_case(name, n, minimum):
    k = {r: "@" + r for r in "aucedf"}
    k["spl"] = token

    def key(r):
        return bytes(address(k[r]))

    k["s"] = str(Pubkey.find_program_address([b"vault", key("a")], address(pid))[0])

    def record(owner, raw):
        return dict(owner=owner, lamports=10**8, data=raw.hex())

    v, x, y = 40000, 100000, 180000

    def ledger(value):
        return record(
            "$program",
            struct.pack("<Q", 43) + key("a") + struct.pack("<Q", value) + key("c") + key("d"),
        )

    def balances(v, x, y, e, f):
        result = dict(s=ledger(v))
        for r, b in zip("cdef", [x, y, e, f]):
            result[r] = record(
                "spl",
                bytes(address("@" + ("X" if r in "ce" else "Y")))
                + key("s" if r in "cd" else "a")
                + struct.pack("<Q", b)
                + bytes(36)
                + bytes([1])
                + bytes(56),
            )
        return result

    q, new = {
        "swap": (y * n * 997 // (x * 1000 + n * 997), v + n * 3 // 1000),
        "stake": (n * v // x, v + n * v // x),
        "repay": (n * y // v, v - n),
        "fill": (n // 10, v - n // 10),
    }[name]
    initial = balances(v, x, y, 50000, 10)
    neg = minimum > q
    expected = initial if neg else balances(new, x + n, y - q, 50000 - n, 10 + q)
    ix = dict(
        accounts=[["a", "s"]] + [[r, "w"] for r in "scedf"] + [["spl", ""]],
        data=data(1, n, minimum),
    )
    case = dict(
        program=pid,
        keys=k,
        initial=dict(initial, a=dict(lamports=10**8), u=dict(lamports=10**9)),
        steps=[dict(label=name, payer="u", ix=[ix])],
    )
    return case, expected, neg, q


def integrated():
    with (out / "integrated.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow("group name op i negative impl bytes cu status ok hash".split())
        for name in ("swap", "stake", "repay", "fill"):
            for n in (10, 100, 1000, 3000, 9990, 20000):
                q = run_case(name, n, 0)[3]
                for minimum in (0, q, q + 1):
                    case, expected, neg, _ = run_case(name, n, minimum)
                    msg = None
                    for impl in ("rootbit", "rust", "anchor"):
                        elf = (out / f"{name}-{impl}.so").read_bytes()
                        r = replay(case, elf)[0]
                        if msg and msg != r["message"]:
                            raise ValueError("different messages")
                        msg = r["message"]
                        ok = (r["status"] is not None) == neg
                        for role, spec in case["initial"].items():
                            a = r["accounts"][role]
                            owner = {"spl": token, "$program": pid, None: str(Pubkey.default())}[
                                spec.get("owner")
                            ]
                            ok &= (
                                a["data"] == expected.get(role, spec).get("data", "")
                                and a["owner"] == owner
                                and a["lamports"]
                                == spec["lamports"] - (r["fee"] if role == "u" else 0)
                            )
                        ok &= sum(map(len, r["cpi"])) == (0 if neg else 2)
                        w.writerow(
                            [
                                "integrated",
                                name,
                                n,
                                minimum,
                                neg,
                                impl,
                                len(elf),
                                r["cu"],
                                r["status"],
                                ok,
                                digest(elf),
                            ]
                        )


if __name__ == "__main__":
    integrated()
