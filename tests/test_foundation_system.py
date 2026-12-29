"""Independent checks of raw instruction lengths and terminal System CPI."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "solders required")
class SystemCreation(unittest.TestCase):
    def test_short_and_excess_raw_roles_are_distinct(self):
        from scale.foundation import system as s
        image = s.compile_system()
        roles = [s.AccountMeta(s.FUND, True, True), s.AccountMeta(s.DEST, True, True),
                 s.AccountMeta(s.SYSTEM, False, False), s.AccountMeta(s.WRONG_SYSTEM, False, False)]
        for n, reason in ((2, s.InstructionErrorFieldless.NotEnoughAccountKeys),
                          (4, s.InstructionErrorCustom(1))):
            vm = s.LiteSVM()
            vm.add_program(s.PROGRAM, image)
            vm.set_account(s.FEE, s.Account(s.CASH, b"", s.SYSTEM))
            vm.set_account(s.FUND, s.Account(s.CASH, b"", s.SYSTEM))
            ix = s.Instruction(s.PROGRAM, b"", roles[:n])
            tx = s.Transaction.new_signed_with_payer([ix], s.FEE, [s.PAYER, s.ACTOR, s.NEW], vm.latest_blockhash())
            result = vm.send_transaction(tx)
            self.assertEqual(result.err(), s.TransactionErrorInstructionError(0, reason))
            self.assertFalse(any(result.meta().inner_instructions()))
            self.assertEqual(vm.get_balance(s.FUND), s.CASH)
            self.assertEqual(vm.get_balance(s.FEE), s.CASH - 15000)
            self.assertIsNone(vm.get_account(s.DEST))

    def test_wire_length_rent_and_rollback(self):
        from scale.foundation import system
        native, pin = system.run()
        self.assertEqual(native["rootbit_sha256"], pin["rootbit_sha256"])
        self.assertEqual(native["cases"], pin["cases"])
        for row in (native, pin):
            self.assertEqual(row["status"], "model-only")
            self.assertIsNone(row["upstream_sha256"])
            cases = {case["name"]: case for case in row["cases"]}
            self.assertEqual(len(cases), 11)
            self.assertTrue(all(c["upstream_cu"] is None for c in cases.values()))
            self.assertEqual(cases["space 835"]["wire_bytes"], 1232)
            self.assertEqual(cases["space 0"]["rent"], [890880])
            normal = cases["space 512"]
            varied = cases["same length different bytes"]
            changed = cases["alternate rent"]
            self.assertEqual(normal["rent"], [4454400])
            self.assertNotEqual(normal["tx_sha256"], varied["tx_sha256"])
            self.assertEqual(normal["rent"], varied["rent"])
            self.assertEqual(normal["tx_sha256"], changed["tx_sha256"])
            self.assertEqual(changed["rent"], [1106560])
            self.assertEqual(cases["insufficient balance"]["error"], 1)
            self.assertEqual(cases["already in use"]["error"], 0)
            late = cases["late duplicate"]
            self.assertEqual((late["error"], late["error_index"], late["cpis"]), (0, 1, 2))

    def test_permission_failures_cost_a_fee_but_never_invoke_system(self):
        from scale.foundation import system
        image = system.compile_system()
        for name, error in system.PERMISSIONS.items():
            receipt, _ = system.replay(image, name, (b"\0",), error)
            self.assertEqual(receipt["cpis"], 0)
            self.assertEqual(receipt["fee"], 10000 if name.startswith("unsigned") else 15000)

    def test_originals_required_for_differential_evidence(self):
        from scale.foundation import system
        with TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                system.run(Path(tmp))
            with self.assertRaises(FileNotFoundError):
                system.differences(Path(tmp))
            with self.assertRaises(FileNotFoundError):
                system.sweep(Path(tmp))
            peer = Path(tmp, system.PATHS[0] + ".so")
            peer.parent.mkdir(parents=True)
            peer.write_bytes(system.compile_system())
            with self.assertRaisesRegex(ValueError, "PrivilegeEscalation"):
                system.differences(Path(tmp))
            with self.assertRaisesRegex(ValueError, "MissingAccount"):
                system.policy_cases(Path(tmp))
        with self.assertRaises(ValueError):
            system.differences(None)
        with self.assertRaises(ValueError):
            system.sweep(None)
        with self.assertRaises(ValueError):
            system.policy_cases(None)

    def test_runtime_diagnostic_identifies_the_account_and_permission(self):
        from unittest.mock import Mock
        from scale.foundation import system
        meta = Mock()
        expected = f"{system.FUND}'s writable privilege escalated"
        meta.logs.return_value = [expected]
        system.check_diagnostic(meta, expected)
        for lines in ([], ["Program log: " + expected], [expected, expected],
                      [f"{system.DEST}'s writable privilege escalated"],
                      [f"{system.FUND}'s signer privilege escalated"]):
            with self.subTest(lines=lines), self.assertRaisesRegex(ValueError, "diagnostic"):
                meta.logs.return_value = lines
                system.check_diagnostic(meta, expected)
