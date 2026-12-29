"""A declaration's spelling must not change a checked program's behavior."""

from importlib.util import find_spec
from struct import pack
import unittest

from scale.survey.check_entries import check_inventory, measure, receipt
from scale.survey.entry_model import INITIAL, LIMIT, programs


class EntryEquivalence(unittest.TestCase):
    def test_intermediates_and_first_error(self):
        # The final mathematical value would fit, but the first addition fails.
        program = next(p for p in programs() if p.label == "nested + 1 then - 2")
        self.assertEqual(program.expected(LIMIT, 1), (711, INITIAL))
        self.assertEqual(program.expected(LIMIT, 2), (11, INITIAL))
        self.assertEqual(program.expected(7, 2), (712, INITIAL))
        self.assertEqual(program.expected(7, 0), (None, pack("<QQ", 81, 6)))

    def test_shared_wrong_receipts_are_rejected(self):
        # A comparison between two compiler profiles alone would miss these.
        program = next(p for p in programs() if p.name == "wire8" and p.label == "direct + 1 then + 1")
        correct = pack("<QQ", 81, 9)
        error = "TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom(711))))"
        receipt(program, 7, 0, (None, correct, 10000, b"tx"))
        receipt(program, 7, 1, (error, INITIAL, 10000, b"tx"))
        for gate, status, state, fee in (
            (0, None, pack("<QQ", 81, 1), 10000),
            (0, None, correct, 5000),
            (1, error.replace("711", "712"), INITIAL, 10000),
            (1, error.replace("((0,", "((1,"), INITIAL, 10000),
            (1, error, correct, 10000),
        ):
            with self.subTest(gate=gate, status=status, fee=fee):
                with self.assertRaises(AssertionError):
                    receipt(program, 7, gate, (status, state, fee, b"tx"))

    @unittest.skipIf(find_spec("solders") is None, "solders required")
    def test_generated_programs_and_renamings(self):
        from test_compact_families import execute
        report = measure(programs(), execute)
        check_inventory(report)
        with self.assertRaisesRegex(ValueError, "changed entry corpus"):
            check_inventory(dict(report, rows=report["rows"][:-1]))
        cases = report["rows"][0]["profiles"]["checked"]["cases"]
        # Both gates give 711. Losing the extreme input leaves totals unchanged.
        cases[7] = cases[6]
        with self.assertRaisesRegex(ValueError, "incomplete profile or input inventory"):
            check_inventory(report)
