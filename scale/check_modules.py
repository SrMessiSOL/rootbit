from tempfile import TemporaryDirectory
from run_numbers import execute, raw, Path
from rb import project
from rb.dispatch import bundle

with TemporaryDirectory() as tmp:
    p = Path(tmp) / "example"
    project.create(p)
    lib = p / "mathlib.root"
    lib.write_text(
        "native fn inc(x:u64) -> u64 = x + 1\nnative fn twice(x:u64) -> u64 = inc(x) + inc(x)\n"
    )
    project.change(p, lib)
    routes = []
    for i in range(3):
        src = f"""program replay
checked integers
use mathlib as math
input tag:u8 x:u64
account result signer mut owned value:u64
require tag == {i}
result.value = math::twice(x)
accept
"""
        routes.append((i, project.source(p / "src/main.root", text=src)))
    a, b = [bundle(routes, share=s) for s in (False, True)]
    print(len(a), len(b))
    assert len(b) < len(a)
    for i in range(3):
        for x in [0, 33, 2**64 - 1]:
            left, right = [execute(elf, raw("u8", i) + raw("u64", x), "00" * 8) for elf in (a, b)]
            assert left == right
            assert left[:2] == (
                (None, raw("u64", 2 * (x + 1))) if x < 2**63 - 1 else ([0, 11], "00" * 8)
            )
            print(i, x, left)

    # Different leaf bodies cannot share code just because names agree.
    distinct = [(i, s.replace("x + 1", "x + 2") if i == 1 else s) for i, s in routes]
    elf = bundle(distinct)
    for tag in range(3):
        assert execute(elf, raw("u8", tag) + raw("u64", 1), "00" * 8)[:2] == (
            None,
            raw("u64", 6 if tag == 1 else 4),
        )
    try:
        project.validate(b"native fn f(x:u64) -> u64 = x\naccept\n")
    except ValueError:
        pass
    else:
        raise AssertionError("executable package")
