"""Independent unit conversion, including unreachable-in-the-port operand ranges."""

from random import Random
from tempfile import TemporaryDirectory
from pathlib import Path
from check_memory import run


def wide(n):
    return n.to_bytes(16, "little")


def main():
    if not __debug__:
        raise RuntimeError("assertions required")
    random = Random(991233)
    mask = (1 << 64) - 1
    full = (1 << 128) - 1
    with TemporaryDirectory() as directory:
        for i, factor in enumerate((0, 1, 2, 987654321, 1 << 32, (1 << 32) + 1, (1 << 45) - 7, mask, mask + 1)):
            bound = mask // max(1, factor)
            values = sorted({0, 1, mask, mask + 1, full, max(bound - 1, 0), bound, bound + 1})
            if factor:
                threshold = full // factor
                values = sorted(set(values) | {threshold - 1, threshold, min(full, threshold + 1)})
            pairs = [(x, d) for x in values for d in [0, 1, 2, mask, mask + 1, full]]
            for _ in range(35):
                pairs.append((random.getrandbits(128), random.getrandbits(128)))
                pairs.append((random.randint(0, bound), random.getrandbits(64)))
            cases = []
            for x, d in pairs:
                result = x * factor // d if d else full + 1
                cases.append(([], wide(x) + wide(d), wide(result) if result <= full else None))
            for order, operands in enumerate((f"x, {factor}", f"{factor}, x")):
                path = Path(directory) / f"convert{i}_{order}.root"
                path.write_text(f"""program convert
checked integers
input x:u128 denominator:u128
account result mut owned converted:u128
result.converted = 42
result.converted = mul_div_floor({operands}, denominator)
accept
""")
                run(path, cases, prior=wide(31))


if __name__ == "__main__":
    main()
