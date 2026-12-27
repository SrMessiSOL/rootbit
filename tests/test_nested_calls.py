"""Two pairs of handlers, two frame-preserving parents and one shared suffix."""
from importlib.util import find_spec
from struct import pack, pack_into
import unittest

from rb.dispatch import bundle
from rb.layout_choice import choose_layout
from rb.outline import closed_suffix
from tools.check_bundle import check_bundle
from tools.check_writes import decode
from test_shared_calls import MAX, POLICY, freight, replay, schedule


def routes(week):
    source, arg = (schedule, "start") if week else (freight, "units")
    line = f"var x:u64 = {arg}\n"
    return [(i+1, source(bool(i % 2)).replace(line, f"var x:u64 = {arg} % {97+i//2}\n"))
            for i in range(4)]


def cases(week):
    count = 7 if week else 8
    table = bytes(range(1, 8)) if week else pack("<8Q", *range(1, 9))
    initial = (b"" if week else table) + pack("<Q", 91)
    for i in range(4):
        def msg(slot, n):
            return pack("<BQQ", i+1, slot, n) + (table if week else b"")
        for slot, n in ((0, 5), (count-1, 97), (2, 999)):
            x = n % (97+i//2)
            if week:
                for j in range(8):
                    x = x*(2+j) + 7+j
                x += sum(range(60, 70)) + i%2
            else:
                for j in range(10):
                    x = (x+j+2)*(j+3)
                x += sum(range(30, 40)) + (n+1)*(i%2)
            yield initial, [msg(slot, n)], None, initial[:-8]+pack("<Q", x+slot+1)
        yield initial, [msg(count, 0)], 13, initial
        overflow_first = not week and i%2
        yield initial, [msg(MAX, MAX)], 11 if overflow_first else 13, initial
        yield initial, [msg(1, 99), msg(MAX, 0)], 13, initial
        if not week:
            full = pack("<Q", MAX) + initial[8:]
            yield full, [msg(0, 101)], 11, full


def profile(week, allowance):
    programs = routes(week)

    def evaluate(image, **policy):
        check_bundle(programs, image, numeric=True, **policy)
        for i, (initial, messages, error, expected) in enumerate(cases(week)):
            receipt, cu = replay(image, initial, messages, 1)
            status = receipt[0]
            assert receipt[1].data == expected
            if error is None:
                assert status is None
            else:
                assert status[0] == len(messages)-1 and f"Custom({error})" in status[1]
            yield str(i), receipt, cu

    return choose_layout(programs, evaluate, max_extra_cu=allowance, consider_nested=True,
                         typed_ranges=True, register_alloc=True)[1]


class Nesting(unittest.TestCase):
    def test_gates_and_backedge(self):
        for bad in (dict(), dict(outline=True), dict(typed_ranges=True)):
            with self.assertRaises(ValueError):
                bundle(routes(True), nested=True, **bad)
        word = pack("<BBhi", 0xb7, 2, 0, 3)
        jump = pack("<BBhi", 0x15, 2, -2, 1)
        self.assertIsNone(closed_suffix(word + jump + word*50))

    @unittest.skipUnless(find_spec("z3"), "install z3-solver")
    def test_each_link_and_failure_edge(self):
        for week in (False, True):
            programs = routes(week)
            flat = bundle(programs, **POLICY)
            image = bundle(programs, nested=True, **POLICY)
            self.assertLess(len(image), len(flat))
            def verify(z):
                return check_bundle(programs, z, numeric=True, nested=True, **POLICY)
            reads = [h["numeric_sites"][0] for h in verify(image)["handlers"]]
            for key, count in (("call_pc", 4), ("callee", 2), ("nested_call_pc", 2),
                               ("nested_callee", 1), ("pc", 1)):
                self.assertEqual(len({r[key] for r in reads}), count)
            if not week:
                self.assertEqual({s["frame_bias"] for s in reads}, {-16, 0})
            code = decode(image)
            guard = reads[0]["guard_pc"]
            reject = guard + 1 + code[guard][3]
            for pc in {p for r in reads for p in (
                    r["call_pc"], r["callee"], r["nested_call_pc"], r["nested_call_pc"]+1,
                    r["nested_callee"], guard, reject, r["pc"])}:
                damaged = bytearray(image)
                damaged[120+8*pc+4] ^= 1
                with self.subTest(week=week, pc=pc), self.assertRaises(ValueError) as exc:
                    verify(bytes(damaged))
                self.assertNotIn("image differs from link recipe", str(exc.exception))
            damaged = bytearray(image)
            pc = reads[0]["nested_call_pc"]
            pack_into("<i", damaged, 120+8*pc+4, reads[2]["callee"]-pc-1)
            with self.assertRaises(ValueError) as exc:
                verify(bytes(damaged))
            self.assertNotIn("image differs from link recipe", str(exc.exception))

    @unittest.skipUnless(find_spec("solders") and find_spec("z3"), "install solders and z3-solver")
    def test_per_case_admission(self):
        for week in (False, True):
            strict = profile(week, 0)
            self.assertEqual(strict["selected"], "inline")
            saved = strict["candidates"][-1]
            self.assertFalse(saved["eligible"])
            self.assertLess(saved["bytes"], strict["candidates"][1]["bytes"])
            self.assertLessEqual(saved["max_increase"], 20)
            relaxed = profile(week, saved["max_increase"])
            self.assertEqual(relaxed["selected"], "nested")
            self.assertEqual(relaxed["candidates"][-1]["cu"], saved["cu"])


if __name__ == "__main__":
    for week in (False, True):
        report = profile(week, 0)
        for c in report["candidates"]:
            print("schedule" if week else "freight", c["name"], c["bytes"], len(c["cu"]),
                  sum(c["cu"]), c["max_increase"], c["slower"])
