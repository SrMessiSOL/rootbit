"""Exact static size accounting on independent words and linked programs."""
from hashlib import sha256
from struct import pack
import unittest

from rb.dispatch import bundle
from rb.sbpf import elf
from tools.profile_elf import CATEGORIES, profile


def slot(op, regs=0, offset=0, imm=0):
    return pack("<BBhi", op, regs, offset, imm)


EXIT = slot(0x95)
WIDE = slot(0x18, 2, imm=44) + slot(0, imm=1)
COUNTER = """program count
checked integers
input tag:u8 units:u64
account state mut owned count:u64
state.count = state.count + units
accept
"""
METER = """program measure
checked integers
input tag:u8 units:u64
account state mut owned count:u64
native fn adjust(x:u64, y:u64) -> u64 = x + y
state.count = adjust(state.count, units)
accept
"""


class ProfileTests(unittest.TestCase):
    def test_physical_words(self):
        # The helper uses r1 for a caller frame. An r1 load is not r10.
        code = (slot(0x79, 0xa2, -8) + slot(0x73, 0x2a, -1)
                + slot(0x85, 0x10, imm=2) + slot(0x85, imm=-1) + EXIT
                + slot(0x69, 0x12, 4) + slot(0x63, 0x21, 8) + WIDE + EXIT)
        image = elf(code)
        report = profile(image, [("start", 0, 5), ("helper", 5, 10), ("empty", 10, 10)])
        self.assertEqual(report["sha256"], sha256(image).hexdigest())
        self.assertEqual(report["elf_bytes"], 200)
        self.assertEqual(report["header_bytes"], 120)
        self.assertEqual(report["text_bytes"], 80)
        self.assertEqual(report["slots"], 10)
        self.assertEqual(report["stack_bytes"], 16)
        for key in ("stack_loads", "stack_stores", "other_loads", "other_stores", "local_calls", "syscalls"):
            self.assertEqual(report[key], 1)
        self.assertEqual(report["other_slots"], 4)
        self.assertEqual([r["stack_bytes"] for r in report["regions"]], [16, 0, 0])
        self.assertEqual([r["text_bytes"] for r in report["regions"]], [40, 40, 0])
        self.assertEqual(dict(report, regions=[]), profile(image))

    def test_dispatch_partition(self):
        routes = [(1, COUNTER), (2, METER), (3, COUNTER)]
        for long in (False, True):
            layout = []
            options = dict(long_dispatch=long, outline=True, repeats=True)
            image = bundle(routes, _layout=layout, **options)
            self.assertEqual(image, bundle(routes, **options))
            report = profile(image, layout)
            self.assertEqual([r["name"] for r in report["regions"]],
                             ["dispatch", "handler 1", "handler 2", "shared", "native"])
            self.assertGreater(report["regions"][-1]["text_bytes"], 0)
            self.assertEqual(report["regions"][0]["local_calls"], 2 if long else 0)
            self.assertEqual(report["slots"], sum(report[k] for k in CATEGORIES))
            self.assertEqual(report["elf_bytes"], report["header_bytes"] + report["text_bytes"])
            self.assertEqual(profile(image), dict(report, regions=[]))

    def test_reject_splits_holes_and_overlaps(self):
        image = elf(WIDE + EXIT)
        for layout in ([], True, [("a", 0)], [("a", 0, 4)], [("a", 1, 3)],
                       [("a", 0, 2)], [("a", False, 3)], [("", 0, 3)],
                       [("a", 0, 2), ("a", 2, 3)], [("a", 0, 2), ("b", 1, 3)],
                       [("a", 0, 1), ("b", 1, 3)]):
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                profile(image, layout)

    def test_reject_malformed_images(self):
        for image in (None, b"", elf(b""), elf(EXIT)[:-1], elf(EXIT) + EXIT,
                      b"?" + elf(EXIT)[1:], elf(WIDE[:8]), elf(WIDE[:8] + EXIT),
                      elf(slot(0)), elf(slot(0x85, 0x20)), elf(slot(0x85, 0x10)),
                      elf(slot(0x85, 0x10, imm=1) + WIDE + EXIT)):
            with self.subTest(image=image), self.assertRaises(ValueError):
                profile(image)
