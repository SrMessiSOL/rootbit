"""Build the same staking pilot with direct branches or indexed public keys."""
from hashlib import sha256
from pathlib import Path

from rb.compiler import Compiler
from rb.ir import encode
from rb.language import Program


SOURCE = Path(__file__).with_name("staking.root").read_text(encoding="ascii")
CAPACITIES = (4, 8, 16, 24, 32)
CONTROL = "55d5313fac74494721cb280632876d19dc402d7a980a9ae509d3ca65b56f7e0c"


def source(capacity, *, expanded):
    if capacity not in CAPACITIES:
        raise ValueError("unsupported benchmark capacity")
    text = (SOURCE.replace("[32]", f"[{capacity}]")
            .replace("idx < 32", f"idx < {capacity}")
            .replace("limit 32", f"limit {capacity}")
            .replace("size == 1928", f"size == {136 + 56 * capacity}"))
    if not expanded:
        return text

    # Reconstruct the original unrolled pilot, including the order of checks.
    begin = text.index("            for j in")
    end = text.index("        var duration")
    scan = "".join(f"""            if idx > {i}
                require wallet.key != pool.owners[{i}]
            end
""" for i in range(capacity))
    select = "".join(f"""        if idx == {i}
            if pool.checkpoints[{i}] == 0
                pool.owners[{i}] = wallet.key
            else
                require pool.owners[{i}] == wallet.key
            end
        end
""" for i in range(capacity))
    return text[:begin] + scan + """            pool.count = pool.count + 1
        end
""" + select + text[end:]


def build(capacity, *, expanded, compact_errors=True):
    text = source(capacity, expanded=expanded)
    compiler = Compiler(Program(encode(text, native_loops=not expanded)))
    compiler.compact_errors = compact_errors
    return compiler.build()[0]


if __name__ == "__main__":
    print("positions expanded indexed indexed_sha256")
    for n in CAPACITIES:
        before = build(n, expanded=True)
        after = build(n, expanded=False)
        print(n, len(before), len(after), sha256(after).hexdigest())
