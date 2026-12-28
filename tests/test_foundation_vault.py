"""The debit uses a typed immutable local and the bank's zero-data rent."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rb import ir
from rb.compiler import compile_program


class AmountType(unittest.TestCase):
    def test_named_amount_is_immutable_and_exactly_u64(self):
        path = Path(__file__).resolve().parents[1] / "scale/foundation/vault_native.root"
        source = path.read_text(encoding="utf8")
        compile_program(ir.encode(source))
        for decl in ("var fee:u64 = rent_minimum(0)", "let fee:u8 = 7",
                     "let fee:i64 = 7", "let fee:u128 = 7"):
            with self.subTest(decl=decl), self.assertRaisesRegex(ValueError, "immutable u64"):
                compile_program(ir.encode(source.replace("let fee:u64 = rent_minimum(0)", decl)))


@unittest.skipUnless(find_spec("solders"), "solders required")
class Vault(unittest.TestCase):
    def test_debit_and_transaction_rollback(self):
        from scale.foundation import vault
        native, pin = vault.run()
        self.assertNotEqual(native["rootbit_sha256"], pin["rootbit_sha256"])
        for row, count in ((native, 10), (pin, 11)):
            self.assertEqual(row["status"], "model-only")
            cases = {c["name"]: c for c in row["cases"]}
            self.assertEqual(len(cases), count)
            self.assertTrue(all(c["cpis"] == 0 and c["upstream_cu"] is None for c in cases.values()))
            before, changed = cases["fresh"], cases["alternate rent"]
            self.assertEqual(before["tx_sha256"], changed["tx_sha256"])
            self.assertEqual(before["initial_balance"], changed["initial_balance"])
            self.assertEqual((before["rent"], changed["rent"]), (890880, 221312))
            self.assertEqual((before["debit"], changed["debit"]), (890880, 221312))
            self.assertEqual(cases["repeat"]["debit"], 2 * before["rent"])
            self.assertEqual(cases["late missing system"]["debit"], 0)
            self.assertEqual((before["fee"], cases["unsigned destination"]["fee"]), (10000, 5000))
            self.assertEqual(cases["exact balance"]["initial_balance"], before["rent"])
            self.assertEqual(cases["missing system"]["error_index"], 0)
            self.assertEqual(cases["late missing system"]["error_index"], 1)
            rent = cases["insufficient remaining rent"]
            self.assertIsNone(rent["error_index"])
            self.assertIsNotNone(rent["rent_error_account"])
            self.assertEqual(sum(c["error"] is not None for c in cases.values()), 3)

    def test_policy_gaps_require_upstream_images(self):
        from scale.foundation import vault
        with self.assertRaises(ValueError):
            vault.policy_cases(None)
        with TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                vault.run(Path(tmp))
            with self.assertRaises(FileNotFoundError):
                vault.policy_cases(Path(tmp))
            fake = Path(tmp, vault.PATHS["native"] + ".so")
            fake.parent.mkdir(parents=True)
            fake.write_bytes(vault.compile_vault("native"))
            with self.assertRaisesRegex(ValueError, "ProgramFailedToComplete"):
                vault.policy_cases(Path(tmp))
