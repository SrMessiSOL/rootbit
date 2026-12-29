"""Independent local checks of the reference-only InitDex oracle."""
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
import unittest


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class InitDexAcceptance(unittest.TestCase):
    def test_complete_layouts(self):
        from scale.matrix import lean_init as m
        from solders.pubkey import Pubkey
        vault, bump = Pubkey.find_program_address([b"dvlt", bytes(m.OTHER)], m.PROGRAM)
        dex, token = m.records(bump, 9, 1, vault)
        self.assertEqual((len(dex), len(token)), (80, 165))
        self.assertEqual(dex[:8], b"PDEX"+bytes((bump, 9, 1, 0)))
        self.assertEqual(dex[8:40], bytes(m.MINT))
        self.assertEqual(dex[40:72], bytes(vault))
        self.assertEqual(int.from_bytes(dex[72:], "little"), 1)
        self.assertEqual(token[:32], bytes(m.MINT))
        self.assertEqual(token[32:64], bytes(vault))
        self.assertEqual(token[108], 1)
        self.assertFalse(any(token[64:108]+token[109:]))

    def test_decode_system_instructions(self):
        from scale.matrix import lean_init as m
        from solders.instruction import AccountMeta, Instruction
        from solders.system_program import decode_allocate, decode_assign, decode_transfer
        payer, vault = m.OTHER, m.PROGRAM
        steps = m.cpis(1, payer, vault, 73)
        self.assertEqual(m.cpis(1, payer, vault, 0), steps[1:])
        decoded = []
        for read, (index, pid, keys, payload) in zip(
                (decode_transfer, decode_allocate, decode_assign), steps[:-1], strict=True):
            self.assertEqual((index, pid), (1, m.SYSTEM))
            decoded.append(read(Instruction(pid, payload, [AccountMeta(k, True, True) for k in keys])))
        self.assertEqual(decoded, [dict(from_pubkey=payer, to_pubkey=vault, lamports=73),
                                   dict(pubkey=vault, space=165), dict(pubkey=vault, owner=m.TOKEN)])
        self.assertEqual(steps[-1], (1, m.TOKEN, (vault, m.MINT), bytes([18])+bytes(vault)))

    def test_coverage_and_late_failures(self):
        from scale.matrix import lean_init as m
        cases = list(m.cases(2_039_280))
        self.assertEqual(len(cases), 42)
        self.assertEqual(len({case.name for case in cases}), 42)
        self.assertEqual(sum(case.error is None for case in cases), 10)
        self.assertEqual(sorted(c.index for c in cases if c.index), [1, 1, 1, 2])
        self.assertTrue(all(c.error == m.USED for c in cases if "again" in c.flags))

    def test_reject_wrong_elf_before_vm(self):
        from scale.matrix import lean_init as m
        with patch.object(m.lean, "check_port"), patch.object(Path, "read_bytes", return_value=b"unknown"), \
                patch.object(m, "LiteSVM") as runtime:
            with self.assertRaisesRegex(ValueError, "reference ELF"):
                m.measure(Path("."))
            runtime.assert_not_called()
