from original_cases import *
import abi

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb.dispatch import bundle


def build(routes):
    for i, (tag, src) in enumerate(routes):
        (out / f"handler-{i}-{tag}.root").write_text(src)
        try:
            bundle([(tag, src)])
        except Exception as e:
            raise ValueError((tag, str(e))) from e
    return bundle(routes, errors=abi.errors)


if __name__ == "__main__":
    mismatches = 0
    binary = build(abi.routes())
    print(len(binary))
    (out / "abi.so").write_bytes(binary)
    with (out / "original.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "curve",
                "owner",
                "case",
                "original",
                "rootbit",
                "changes",
                "same_cpi",
                "cu_spl",
                "cu_rb",
            ]
        )
        for curve, param in [(0, 0), (1, 2), (2, 10000)]:
            for fees in [(25, 10000, 0, 0, 0, 0, 0, 0), (25, 10000, 5, 10000, 1, 100, 1, 5)]:
                orig = fixture((out / "upstream.so").read_bytes())
                rb = fixture(binary)
                for name, data, keys in scenarios(curve, param, fees):
                    a, b, c, d = step(orig, data, keys)
                    x, y, z, t = step(rb, data, keys)
                    diff = [i for i, (r, s) in enumerate(zip(c, z)) if r != s]
                    w.writerow([curve, fees[2], name, a, x, diff, d == t, b, y])
                    if diff or a != x or d != t:
                        mismatches += 1
                        print(curve, fees[2], name, a, x, diff, str(t)[:70])
                        if diff:
                            print(
                                [
                                    (
                                        i,
                                        [
                                            (k, v, u)
                                            for k, (v, u) in enumerate(zip(c[i].data, z[i].data))
                                            if v != u
                                        ][:4],
                                    )
                                    for i in diff
                                ]
                            )
                            break
    if mismatches:
        raise SystemExit(1)
