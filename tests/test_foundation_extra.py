"""Guard signed SOL and Anchor transaction models independently of original ELFs."""
from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "solders required")
class Extra(unittest.TestCase):
    def test_writable_order_is_explicit_and_cannot_cross_a_write(self):
        from scale.foundation import extra as e
        from rb.dispatch import bundle
        source = (e.HERE / "extra_counter.root").read_text(encoding="utf8")
        roles = {"mut.state": 2000, "owner.state": 3007}
        default = bundle([(11, source)], errors=roles, **e.OPTIONS)
        cases = {c.name: c for c in e.cases("counter")}
        both = cases["readonly and wrong owner"]
        e.replay(default, both, e.signed(both), 2000)
        e.replay(e.build("counter"), both, e.signed(both), 3007)
        readonly = cases["readonly"]
        for image in (default, e.build("counter")):
            e.replay(image, readonly, e.signed(readonly), 2000)
        update = "state.count = state.count + 1"
        early = source.replace(update+"\n", "").replace("require wire64", update+"\nrequire wire64")
        with self.assertRaisesRegex(ValueError, "leading read-only"):
            bundle([(11, early)], writable_after_guards=True, **e.OPTIONS)
        with self.assertRaisesRegex(ValueError, "writable constraints"):
            bundle([(11, source)], writable_after_guards=True)

    def test_signed_models_cover_success_rejection_and_order(self):
        from scale.foundation import extra as e
        for example, expected in (("native", (6, 8, 1)), ("pinocchio", (6, 8, 1)),
                                  ("counter", (3, 11, 0)), ("lever", (3, 14, 0)), ("checking", (2, 8, 0))):
            image = e.build(example)
            cases = list(e.cases(example))
            self.assertEqual(len(cases), len({c.name for c in cases}))
            self.assertEqual((sum(c.error is None for c in cases),
                              sum(c.error is not None and c.peer_error is None for c in cases),
                              sum(c.peer_error is not None for c in cases)), expected)
            for case in cases:
                with self.subTest(example=example, case=case.name):
                    if case.error is not None:
                        self.assertFalse(case.changes)
                    if case.peer_error is not None:
                        self.assertNotEqual(case.error, case.peer_error)
                    e.replay(image, case, e.signed(case), case.error)

    def test_missing_late_transfer_and_wrong_cpi_data_cannot_match(self):
        from scale.foundation import extra as e
        image = e.build("native")
        cases = {c.name: c for c in e.cases("native")}
        failed = cases["system rollback insufficient funds"]
        self.assertEqual(failed.transfers, (10, e.CASH))
        for incorrectly_expected in ((10,), (10, e.CASH-1)):
            with self.assertRaisesRegex(ValueError, "transfer trace"):
                e.replay(image, replace(failed, transfers=incorrectly_expected), e.signed(failed), failed.error)
        # Substituting Rootbit for the reference must still catch the difference.
        unsigned = cases["system unsigned"]
        with self.assertRaisesRegex(ValueError, "PrivilegeEscalation"):
            e.replay(image, unsigned, e.signed(unsigned), unsigned.peer_error)

    def test_same_message_different_account_and_corrupt_discriminator_suffix(self):
        from scale.foundation import extra as e
        for example in ("counter", "lever"):
            cases = {c.name: c for c in e.cases(example)}
            initial, wrong, altered = (cases[n] for n in ("initial", "account discriminator",
                                                           "instruction discriminator"))
            self.assertEqual(bytes(e.signed(initial)), bytes(e.signed(wrong)))
            self.assertNotEqual(e.state_hash(initial.accounts), e.state_hash(wrong.accounts))
            a, b = initial.calls[0].data, altered.calls[0].data
            self.assertEqual(a[:7], b[:7])
            self.assertNotEqual(a[7], b[7])
            self.assertEqual((wrong.error, altered.error), (3002, 101))
            with self.assertRaisesRegex(ValueError, "account drift"):
                e.replay(e.build(example), replace(initial, changes={}), e.signed(initial), None)

    def test_missing_duplicate_or_unbound_inventory(self):
        from scale.foundation import extra as e
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, framework, address = e.target("native")
            inventory = root / "foundation.json"
            row = dict(path=path, framework=framework, program_id=str(address), topic="basics/transfer-sol",
                       elf_sha256="0"*64, elf_bytes=3)
            inventory.write_text(json.dumps(dict(commit=e.COMMIT, rows=[row])), encoding="utf8")
            with self.assertRaises(FileNotFoundError):
                e.run("core", inventory, root)
            elf = root / (path + ".so")
            elf.parent.mkdir(parents=True)
            elf.write_bytes(b"elf")
            with self.assertRaisesRegex(ValueError, "unmatched upstream image"):
                e.run("core", inventory, root)
            for commit, rows in ((e.COMMIT, [row, row]), ("different", [row])):
                inventory.write_text(json.dumps(dict(commit=commit, rows=rows)), encoding="utf8")
                with self.assertRaisesRegex(ValueError, "unexpected upstream inventory"):
                    e.run("core", inventory, root)
