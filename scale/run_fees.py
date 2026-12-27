from run_numbers import execute, out, Path, Compiler, Program, ir
import struct, csv

src = Path(__file__).with_name("dlmm_fees.root").read_text()
binary = Compiler(Program(ir.encode(src))).build()[0]
(out / "dlmm_fees.so").write_bytes(binary)
with (out / "fees.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow("idx mode amount rate fee bytes cu".split())
    for idx in [0, 3, 7, 8]:
        for rate in (0, 1, 3000000, 100000000, 100000001):
            old = struct.pack("<BQQ", 2, rate, 42) * 8
            for mode in (0, 1, 2):
                for amount in (0, 1, 10**9 - 1, 2**63, 2**64 - 1):
                    fail = idx >= 8 or rate > 10**8 or mode > 1
                    div = 10**9 - (rate if mode else 0)
                    fee = -(-amount * rate // div)
                    expect = bytearray(old)
                    if not fail:
                        struct.pack_into("<BQQ", expect, idx * 17, mode, rate, fee)
                    status, data, cu = execute(
                        binary, struct.pack("<QBQ", idx, mode, amount).hex(), old.hex()
                    )
                    if bool(status) != fail or data != expect.hex():
                        raise ValueError(
                            (idx, rate, mode, amount, status, data[:36], expect.hex()[:36])
                        )
                    w.writerow([idx, mode, amount, rate, "error" if fail else fee, len(binary), cu])
print(len(binary))
