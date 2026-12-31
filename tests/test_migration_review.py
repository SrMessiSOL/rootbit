"""Behavior from #60 and #73, exercised on the shared compiler."""
from struct import pack
import unittest

from rb import build_profile
from test_compact_families import LiteSVM, execute


COUNTER = """program increment
checked integers
input delta:u64 steps:u16
account counter signer mut owned marker:u8 value:u64 updates:u16
counter.value = counter.value + delta
counter.updates = counter.updates + steps
accept
"""

LINE = """program draw
checked integers
input amount:u64
account line signer mut owned pool_key:pubkey borrower:pubkey ceiling:u64 debt:u64 active:u8
require line.active == 1 else 224
require amount > 0 else 225
require amount <= line.ceiling - line.debt else 226
line.debt = line.debt + amount
accept
"""


def emit(source):
    _, compiler = build_profile.prepare(source, {})
    return compiler.build()[0]


@unittest.skipIf(LiteSVM is None, "requires solders")
class MigrationCases(unittest.TestCase):
    def test_second_add_rolls_back_first_write(self):
        image = emit(COUNTER)
        for old, delta, count, steps in [(3, 2, 1, 2), (0, 1, 65535, 1),
                                          (2**64-1, 1, 0, 1), (9, 0, 65534, 1)]:
            with self.subTest(old=old, delta=delta, count=count, steps=steps):
                initial = pack("<BQH", 57, old, count)
                (error, state, _, _), _ = execute(image, pack("<QH", delta, steps), initial)
                overflow = old + delta >= 2**64 or count + steps >= 2**16
                if overflow:
                    self.assertIn("Custom(11)", error)
                    self.assertEqual(state, initial)
                else:
                    self.assertIsNone(error)
                    self.assertEqual(state, pack("<BQH", 57, old+delta, count+steps))

    def test_record_migration_requires_an_explicit_decision(self):
        # Two opaque key values, then two balances and the active flag.
        # The other layout has an extra eight-byte field. Never truncate it.
        image = emit(LINE)
        keys = bytes(range(64))
        current = keys + pack("<QQB", 100, 40, 1)
        old = keys + pack("<QQQB", 100, 40, 1, 1)
        self.assertEqual((len(current), len(old)), (81, 89))
        for initial, amount, failure in [
            (current, 60, None), (current, 61, 226),
            (current[:-1] + bytes(1), 0, 224), (current, 0, 225),
            (old, 60, "length"), (current[:-1], 60, "length"),
        ]:
            with self.subTest(length=len(initial), amount=amount, failure=failure):
                (error, state, _, _), _ = execute(image, pack("<Q", amount), initial)
                if failure is None:
                    self.assertIsNone(error)
                    self.assertEqual(state, keys + pack("<QQB", 100, 100, 1))
                else:
                    self.assertIsNotNone(error)
                    if failure != "length":
                        self.assertIn(f"Custom({failure})", error)
                    self.assertEqual(state, initial)
