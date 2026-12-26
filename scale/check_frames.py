from run_numbers import execute, raw, ir, Compiler, Program


def source(n, native):
    defs = [f"fn f{i}(x:u64) -> u64 = x + {i + 1}" for i in range(n)]
    defs.append("fn twice(x:u64) -> u64 = f0(x) + f0(x)")
    if native:
        defs = ["native " + s for s in defs]
    lines = [
        "program frames",
        "checked integers",
        *defs,
        "input n:u64",
        "account result signer mut owned value:u64",
        "var total:u64 = twice(n)",
    ]
    lines.extend(f"total = total + f{i}(n)" for i in range(n))
    return "\n".join([*lines, "result.value = total", "accept"])


if __name__ == "__main__":
    for count in (1, 2, 4, 8):
        for native in (False, True):
            c = Compiler(Program(ir.encode(source(count, native))))
            binary, _ = c.build()
            for value in (0, 7, 2**64 - 1, 2**63):
                old = "ab" * 8
                status, data, cu = execute(binary, raw("u64", value), old)
                expected = 2 * (value + 1) + count * value + count * (count + 1) // 2
                assert (status, data) == (
                    (None, raw("u64", expected)) if expected < 2**64 else ([0, 11], old)
                ), (count, native, value, status, data)
                if value == 7:
                    print(count, native, c.peak, len(binary), cu)
