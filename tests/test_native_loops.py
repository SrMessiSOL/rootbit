"""Native loop source and binary IR checks. Run from the checkout root."""

import unittest
from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from rb.profile import analyze


def build(source, native=False):
    compiler = Compiler(Program(ir.encode(source, native_loops=native)))
    elf, _ = compiler.build()
    return compiler, elf


HEADER = """program inventory
input cutoff:u64 stop:u64
account cell mut owned kind:u64 value:u64
require cell.kind == 42
"""


def inventory(n):
    return (
        HEADER
        + f"""var count = cell.value
for i in 0..{n}
    if i < cutoff
        count = count + 2
    else
        count = count + 1
    end
    cell.value = count
    require i != stop else 99
done
accept
"""
    )


class Loops(unittest.TestCase):
    def test_back_edge(self):
        c, a = build(inventory(65))
        d, b = build(inventory(257))
        self.assertEqual(len(a), len(b))
        self.assertEqual(list(c.repeat_bounds.values()), [64])
        self.assertGreater(analyze(d)["max_instructions"], analyze(c)["max_instructions"])

    def test_opt_in(self):
        self.assertFalse(build(inventory(4))[0].repeat_bounds)
        self.assertTrue(build(inventory(4), True)[0].repeat_bounds)

    def test_bad_inputs(self):
        for s in [
            inventory(0),
            inventory(65536),
            inventory(65).replace("done", ""),
            inventory(65).replace("cell.value = count", "i = count"),
            inventory(65).replace("end", "done").replace("done\naccept", "end\naccept"),
            inventory(65).replace("accept", "require i > 0\naccept"),
        ]:
            with self.subTest(source=s), self.assertRaises(ValueError):
                build(s)

    def test_proof_boundary(self):
        c = Compiler(Program(ir.encode(inventory(65))))
        with self.assertRaisesRegex(ValueError, "native loop"):
            c.build(verify_all=True)

    def test_nested_cost(self):
        source = (
            HEADER
            + """for i in 0..4
for j in 0..3
cell.value = cell.value + i + j
done
done
accept
"""
        )
        c, _ = build(source, True)
        # Lower than the observed LiteSVM count is an invalid budget.
        self.assertGreaterEqual(analyze(c)["max_instructions"], 204)
        with self.assertRaisesRegex(ValueError, "bound product"):
            build(source.replace("0..4", "0..30000"), True)

    def test_error_contract(self):
        for body in ("prove stop > 0", "close(cell,cell)", "invoke(spl, [], [])"):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "native loop"):
                build(inventory(65).replace("cell.value = count", body))

    def test_loop_local_scope(self):
        c, _ = build(
            inventory(65).replace("cell.value = count", "let x = count\n    cell.value = x")
        )
        self.assertNotIn("x", c.locals)
        self.assertNotIn("i", c.locals)
        self.assertIn("count", c.locals)

    def test_binary_round_trip(self):
        b = ir.encode(inventory(65))
        self.assertEqual(Compiler(Program(b)).build()[0], build(inventory(65))[1])
        with self.assertRaises(ValueError):
            Program(b[:-1])

    def test_local_simulator(self):
        from rb.dev import simulate

        for n in (1, 4, 65, 257):
            c, elf = build(inventory(n), True)
            for stop in (n, n - 1):
                case = dict(
                    inputs=dict(cutoff=n // 2, stop=stop),
                    accounts=dict(cell=dict(kind=42, value=7)),
                    status=0 if stop == n else 99,
                    expect={"cell.value": 7 + n + n // 2 if stop == n else 7},
                )
                simulate(c, elf, case)

    def test_legacy_size_policy(self):
        source = inventory(4)
        self.assertEqual(ir.encode(source), ir.encode(source, native_loops=False))
        self.assertNotEqual(ir.encode(source), ir.encode(source, native_loops=True))

    def test_conditional_scope(self):
        source = (
            HEADER
            + """if stop > 0
for i in 0..65
    cell.value = cell.value + i
done
else
cell.value = 0
end
accept
"""
        )
        from rb.dev import simulate

        c, elf = build(source)
        for stop in [0, 1]:
            simulate(
                c,
                elf,
                dict(
                    inputs=dict(cutoff=0, stop=stop),
                    accounts=dict(cell=dict(kind=42, value=0)),
                    expect={"cell.value": 2080 if stop else 0},
                ),
            )
