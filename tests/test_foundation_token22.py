"""Local compiler checks. Only the separate inventory run can claim upstream comparisons."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "LiteSVM required")
class Token22(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scale.foundation import token22 as t
        cls.t = t
        cls.split = t.build("extensions")
        cls.chain = t.build("extensions", chained=True)
        cls.prefunded = (t.build("extensions", prefund=True), t.build("extensions", chained=True, prefund=True))
        cls.pid = t.Pubkey.from_string(next(iter(t.TARGETS["core"].values())))

    def profiles(self, tag, case, framework="pinocchio"):
        t = self.t
        split, chain = self.prefunded if framework == "anchor" else (self.split, self.chain)
        a = t.mint_trial(self.pid, split, framework, tag, case, "split")
        b = t.mint_trial(self.pid, chain, framework, tag, case, "chained")
        t.receipts_match(a, b, case)
        return a, b

    def test_every_selector_commits_and_reverts_after_setup(self):
        for tag, name in enumerate(self.t.NAMES):
            with self.subTest(op=name):
                a, b = self.profiles(tag, "success")
                self.assertEqual(b["instructions"], 2)
                self.assertGreater(a["instructions"], b["instructions"])
                self.assertGreater(b["rent_debit"], 0)
                self.assertEqual(b["cpis"], len(self.t.ROUTES[tag]) + 1)
                self.assertIsNone(b["error"])
                a, b = self.profiles(tag, "rollback")
                self.assertEqual(b["error"], 13)
                self.assertEqual(b["error_index"], 2)
                self.assertEqual(b["rent_debit"], 0)
                self.assertIsNone(b["state"][str(self.t.MINT)])
                self.assertEqual(b["fee"], 15_000)
                self.assertEqual(b["cpis"], len(self.t.ROUTES[tag]) + 1)

    def test_failures_and_no_freeze_authority(self):
        for tag in (2, 5):
            _, b = self.profiles(tag, "success", "anchor")
            self.assertFalse(b["freeze_authority"])
            _, frozen = self.profiles(tag, "success")
            self.assertNotEqual(b["state"], frozen["state"])
            _, row = self.profiles(tag, "unsigned", "anchor")
            self.assertEqual((row["error"], row["cpis"], row["rent_debit"]), (3, 0, 0))
            _, row = self.profiles(tag, "occupied")
            self.assertEqual((row["error"], row["cpis"], row["rent_debit"]), (13, 0, 0))

    def test_shortfall_and_surplus_preserve_mint_signature_and_order(self):
        t = self.t
        for tag in (2, 5):
            for case, amount in (("short", 1), ("exact", 0), ("occupied", 0), ("nonempty", 0)):
                _, row = self.profiles(tag, case, "anchor")
                self.assertEqual(row["error"], 0 if case == "nonempty" else None)
                self.assertEqual(row["rent_debit"], amount)
                roles = [str(t.MINT)] + ([str(t.WALLET)] if amount else [])
                payload = t.pack("<IQQ", 13, amount, row["mint_bytes"]) + bytes(t.TOKEN)
                self.assertEqual(row["trace"][0], [(2, str(t.SYSTEM), roles, payload.hex())])
            _, rejected = self.profiles(tag, "rollback", "anchor")
            self.assertEqual((rejected["error"], rejected["rent_debit"]), (0, 0))
            self.assertIsNone(rejected["state"][str(t.MINT)])

    def test_matcher_rejects_drift_in_state_trace_transactions_and_first_error(self):
        a, b = self.profiles(6, "rollback")
        for key, bad in (("fee", 0), ("state", {}), ("tx_sha256", a["tx_sha256"]), ("error", 0),
                         ("error_index", 0), ("trace", [])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                altered = deepcopy(b)
                altered[key] = bad
                self.t.receipts_match(a, altered, "rollback")

    def test_anchor_sender_signer_before_cpi_and_token_errors(self):
        t = self.t
        for topic, sample, error in (("basics", "wrong_authority", 4), ("cpi-guard", "enabled", 42)):
            src = next(k for k in t.TARGETS["anchor"] if k.startswith(topic + "/"))
            pid = t.Pubkey.from_string(t.TARGETS["anchor"][src])
            image = t.build(topic)
            for case, code, count in (("unsigned", 3010, 0), (sample, error, 1),
                                      ("disabled" if topic == "cpi-guard" else "success", None, 1)):
                with self.subTest(topic=topic, case=case):
                    row = t.direct_trial(pid, image, topic, case)
                    self.assertEqual((row["error"], row["cpis"]), (code, count))

    def test_inventory_needs_exact_target_and_declared_id(self):
        t = self.t
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inventory = root / "foundation.json"
            suffix, address = next(iter(t.TARGETS["core"].items()))
            path = t.ROOT + suffix
            row = dict(path=path, framework="native", topic=t.ROOT + "extensions",
                       elf_bytes=len(self.chain), elf_sha256=t.sha256(self.chain).hexdigest(), program_id=address)
            inventory.write_text(json.dumps(dict(commit=t.COMMIT, rows=[row])))
            with self.assertRaises(FileNotFoundError):
                t.run("core", inventory, root)
            file = root / (path + ".so")
            file.parent.mkdir(parents=True)
            file.write_bytes(self.chain)
            for bad in ([row, row], [dict(row, program_id="wrong")], [dict(row, elf_sha256="")],
                        [dict(row, framework="pinocchio")], [dict(row, topic="other")]):
                with self.assertRaises(ValueError):
                    inventory.write_text(json.dumps(dict(commit=t.COMMIT, rows=bad)))
                    t.run("core", inventory, root)
