"""Endpoint, control-flow and signed scaling tests for selected records."""
from importlib.util import find_spec
from struct import pack_into
import unittest

from rb.dispatch import bundle
from scale.collections.selection import OPTIONS, build, measure, source
from tools.check_bundle import check_bundle


PROBE = """program select_item
checked integers
input tag:u8 n:u64
account book mut owned sum:u64 cells:opaque64
for i in 0..3
    var idx:u64 = n
    require idx < 4 else 71
    let base:u64 = idx * 16
    let a:u64 = load64(book, base + 16)
    book.sum = book.sum + a
done
accept
"""


def compile_probe(src, **overrides):
    options = dict(OPTIONS, record_bounds=True)
    options.update(overrides)
    routes = [(3, src)]
    im = bundle(routes, **options)
    proof = check_bundle(routes, im, reads=True, **options)
    return im, proof["handlers"][0]["scalar_reads"]


@unittest.skipUnless(find_spec("z3"), "install z3-solver")
class Selection(unittest.TestCase):
    def test_domains_and_invalidations(self):
        standalone = PROBE.replace("for i in 0..3\n", "").replace("done\n", "").replace("    ", "")
        self.assertEqual(compile_probe(standalone)[1][0]["kind"], "selected")
        modulo = PROBE.replace("idx * 16", "(idx % 4) * 16").replace("    require idx < 4 else 71\n", "")
        native = PROBE.replace("for i", "native fn twice(x:u64) -> u64 = x * 2\nfor i").replace(
            "    let a", "    let temp:u64 = twice(n)\n    let a").replace("book.sum + a", "temp + a")
        # A lowered two-limb operation can have different physical spans.
        wide = modulo.replace("(idx % 4)", "u64(u128(idx) % 4)")
        for compact in (False, True):
            for registers in (False, True):
                for src, expected in ((PROBE, "guard"), (modulo, "remainder"),
                                      (native, None), (wide, None)):
                    with self.subTest(compact=compact, registers=registers, source=src):
                        _, (read,) = compile_probe(src, compact_math=compact, register_alloc=registers)
                        if expected:
                            self.assertEqual(read["selection"]["origin"], expected)
                            self.assertEqual(read["selection"]["count"], 4)
                        else:
                            self.assertEqual(read["kind"], "guarded")
        for bad in (PROBE.replace("idx < 4", "idx < 5"),
                    PROBE.replace("idx < 4", "n < 4"),
                    PROBE.replace("let base", "idx = n + 1\n    let base"),
                    PROBE.replace("let a", "idx = n + 1\n    let a"),
                    PROBE.replace("let base", "if n == 0\n        idx = 4\n    end\n    let base"),
                    PROBE.replace("opaque64", "opaque63"),
                    modulo.replace("% 4", "% 5")):
            with self.subTest(source=bad):
                self.assertEqual(compile_probe(bad)[1][0]["kind"], "guarded")

    def test_binary_evidence(self):
        for scan in (False, True):
            image, sites = build(8, scan, True)
            first, second = sites[-2:]
            gate = first["selection"]["gate"]
            self.assertEqual(second["base_from"], first["pc"])
            def reject(copy):
                with self.assertRaises(ValueError):
                    check_bundle([(3, source(8, scan))], bytes(copy), reads=True,
                                 record_bounds=True, **OPTIONS)
            for pc in (gate, first["start"], first["start"]+1, first["pc"], second["pc"]):
                damaged = bytearray(image)
                damaged[120+8*pc+1] ^= 1
                reject(damaged)
            # The retained address must not cross a new entry or a register change.
            target = second["pc"]
            damaged = bytearray(image)
            pack_into("<BBhi", damaged, 120, 0x05, 0, target-1, 0)
            reject(damaged)
            self.assertGreater(target, first["pc"]+1)
            damaged = bytearray(image)
            pack_into("<BBhi", damaged, 120+8*(target-1), 0xb7, 4, 0, 0)
            reject(damaged)

    @unittest.skipUnless(find_spec("solders"), "install solders")
    def test_scaling(self):
        rows = measure()
        self.assertEqual(len(rows), 36)
        self.assertEqual(sum(len(x["selected"]) for x in rows), 216)
        for name in ("courier", "calibration"):
            current = [r for r in rows if r["workload"] == name]
            self.assertEqual(len({r["new_bytes"] for r in current}), 1)
            for count in (1, 4, 8):
                path = [r["selected"][0]["cu"] for r in current if r["jobs"] == count]
                if name == "courier":
                    self.assertEqual(len(set(path)), 1)
                else:
                    self.assertEqual(path, sorted(set(path)))
