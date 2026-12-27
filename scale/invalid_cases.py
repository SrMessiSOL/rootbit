from original_cases import *

codes = [(out / n).read_bytes() for n in ("upstream.so", "abi.so")]
vms = list(map(fixture, codes))
cases = {k: (d, keys) for k, d, keys in scenarios(0, 0, (25, 10000, 0, 0, 0, 0, 0, 0))}
with (out / "invalid.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["case", "original", "rootbit", "same_cpi"])

    def test(label, data, keys):
        a, x = [step(vm, data, keys) for vm in vms]
        print(label, a[0] == x[0], a[0][-17:], x[0][-17:])
        w.writerow([label, a[0], x[0], a[3] == x[3]])
        assert a[0] == x[0] and a[3] == x[3]
        assert a[0] != "ok" and x[0] != "ok" and a[2] == x[2]

    init, ks = cases["init"]
    test("invalid-fees", bytes(1) + u(10000) + init[9:], ks)
    test("invalid-price", init[:65] + bytes([1]) + bytes(32), ks)
    test("invalid-offset", init[:65] + bytes([2]) + bytes(32), ks)
    for vm in vms:
        assert step(vm, init, ks)[0] == "ok"
    test("reinitialize", init, ks)
    data, keys = cases["swap"]
    for label, i, new in [
        ("authority", 1, key(63)),
        ("fee", 8, host),
        ("wrong-mint", 7, fee_key),
        ("source-alias", 3, left),
        ("dest-alias", 6, right),
        ("vault-alias", 5, left),
        ("program", 13, key(66)),
    ]:
        ks = keys.copy()
        ks[i] = new
        test(label, data, ks)
    test("truncated", data[:-1], keys)
    test("unknown", bytes([99]), keys)
