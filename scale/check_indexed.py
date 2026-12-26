from run_numbers import execute, out, Path, Compiler, Program, ir
import struct

sizes = set()

src = Path(__file__).with_name("indexed.root").read_text()
for n in (2, 16, 64):
    code = Compiler(Program(ir.encode(src.replace("[16]", f"[{n}]")))).build()[0]
    for i, q in [(0, 1), (n // 2, 17), (n - 1, 2), (n, 0), (0, 2**64 - 1)]:
        state = list(range(1, 2 * n + 1))

        def pack():
            return struct.pack("<" + "Q" * len(state), *state).hex()

        old = pack()
        status, data, cu = execute(code, struct.pack("<QQ", i, q).hex(), old)
        fail = i >= n or q == 2**64 - 1
        if not fail:
            state[2 * i] += 2 * q + 1
            state[2 * i + 1] += 1
        if bool(status) != fail or data != pack():
            raise ValueError((n, i, q, status, data[:60], pack()[:60]))
    sizes.add(len(code))
    print(n, len(code))
if len(sizes) != 1:
    raise ValueError("record code size scales with capacity")

# Independent layout, noncommutative nested calls and a different field order.
other = """program stock
checked integers
struct Stock reserved:u64 held:u64 sold:u64
native fn difference(x:u64, y:u64) -> u64 = x - y
native fn free(a:u64,b:u64,c:u64) -> u64 = difference(difference(a,b),c)
input i:u64 amount:u64
account state signer mut owned items:Stock[3]
with mut state.items[i] as row
    row.held = free(row.held,row.reserved,amount)
    row.sold = row.sold + amount
endwith
accept
"""
code = Compiler(Program(ir.encode(other))).build()[0]
for q in (3, 9, 18):
    old = struct.pack("<3Q", 2, 10, 1) * 3
    status, data, cu = execute(code, struct.pack("<QQ", 1, q).hex(), old.hex())
    expected = old if q > 8 else old[:24] + struct.pack("<3Q", 2, 8 - q, 1 + q) + old[48:]
    if bool(status) != (q > 8) or data != expected.hex():
        raise ValueError((q, status, data))
