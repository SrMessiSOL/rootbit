"""Independent acceptance, rollback and CPI checks for the Foundation transition fixtures."""
from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "requires the Foundation VM dependencies")
class TransitionTests(unittest.TestCase):
    def test_replay_each_scan_and_check_effect_counts(self):
        from scale.foundation import transition as t
        from scale.foundation.extra import replay, signed
        for example, expected in (("native", (2, 6, 0)), ("pinocchio", (6, 9, 0)), ("anchor", (2, 10, 0)),
                                  ("favorites_native", (3, 3, 4)), ("favorites_pinocchio", (3, 3, 4)),
                                  ("new_system", (1, 7, 3)), ("fund_vault", (3, 7, 6)),
                                  ("visits", (3, 7, 0)), ("preferences", (3, 8, 0)),
                                  ("transfer", (6, 16, 9)), ("token", (5, 8, 12))):
            cases = list(t.cases(example))
            self.assertEqual(len(cases), len({c.name for c in cases}))
            self.assertEqual((sum(c.error is None for c in cases), sum(c.error is not None for c in cases),
                              sum(len(c.expected_trace()) for c in cases)), expected)
            normal, compact = t.build(example), t.build(example, compact_scan=True)
            self.assertLess(len(compact), len(normal))
            for case in cases:
                with self.subTest(example=example, case=case.name):
                    self.assertIsNone(case.peer_error)
                    if case.error is not None:
                        self.assertFalse(case.changes)
                    tx = signed(case)
                    base = replay(normal, case, tx, case.error)
                    self.assertLess(replay(compact, case, tx, case.error), base)

    def test_anchor_fresh_address_signatures_and_late_rollbacks(self):
        from scale.foundation import transition as t
        from scale.foundation.extra import replay, signed
        for name in t.anchor_basics.ROUTES:
            image = t.build(name)
            trial = next(c for c in t.cases(name) if c.name == "rollback wrong discriminator")
            tx = signed(trial)
            self.assertEqual(len(tx.signatures), {"new_system": 3, "visits": 1}.get(name, 2))
            self.assertEqual(trial.calls[0].data[:8], t.anchor_basics.selector(name))
            self.assertNotEqual(trial.calls[1].data[:8], trial.calls[0].data[:8])
            if name in ("new_system", "fund_vault"):
                with self.assertRaisesRegex(ValueError, "transfer trace"):
                    replay(image, replace(trial, inner=()), tx, trial.error)

    def test_favorite_wire_and_rollback_cpi(self):
        from scale.foundation import transition as t
        from scale.foundation.extra import replay, signed
        from struct import pack
        for framework, size in (("native", 16), ("pinocchio", 80)):
            example = "favorites_" + framework
            program = t.target(example)[2]
            key, bump = t.Pubkey.find_program_address([b"favorite", bytes(t.FUND)], program)
            cases = {c.name: c for c in t.cases(example)}
            created = cases["maximum"].changes[key]
            prefix = bytes([1, bump]) if framework == "pinocchio" else bytes([0])
            self.assertEqual(cases["maximum"].calls[0].data, prefix + created.data)
            self.assertEqual(created.data[:8], bytes([255])*8)
            self.assertEqual(len(created.data), size)
            rollback = cases["rollback after creation"]
            self.assertEqual(rollback.inner, ((0, 2, t.SYSTEM, (t.FUND, key),
                                              pack("<IQQ", 0, created.lamports, size) + bytes(program)),))
            with self.assertRaisesRegex(ValueError, "transfer trace"):
                replay(t.build(example), replace(rollback, inner=()), signed(rollback), rollback.error)

    def test_explicit_bump_costs_on_favorites(self):
        from scale.foundation import transition as t
        from scale.foundation.extra import replay, signed
        example = "favorites_pinocchio"
        compact = t.build(example, compact_scan=True)
        inline = t.build(example, compact_scan=True, inline_bump=True)
        gains = 0
        for trial in t.cases(example):
            tx = signed(trial)
            base = replay(compact, trial, tx, trial.error)
            candidate = replay(inline, trial, tx, trial.error)
            self.assertLessEqual(candidate, base)
            gains += candidate < base
        self.assertGreaterEqual(gains, 3)

    def test_reject_omitted_refund_and_damaged_region(self):
        from scale.foundation import transition as t
        from scale.foundation.extra import replay, signed
        image = t.build("pinocchio")
        cases = {c.name: c for c in t.cases("pinocchio")}
        close = cases["update then close"]
        self.assertIsNone(next(v for k, v in close.changes.items() if k != t.FUND))
        self.assertEqual(close.changes[t.FUND].lamports, 2*t.CASH)
        with self.assertRaisesRegex(ValueError, "account drift"):
            replay(image, replace(close, changes={}), signed(close), None)
        update = cases["preserve region"]
        (key, state), = update.changes.items()
        self.assertEqual(state.data[49:], update.accounts[key].data[49:])
        damaged = t.Account(state.lamports, state.data[:49] + bytes(12), state.owner)
        with self.assertRaisesRegex(ValueError, "account drift"):
            replay(image, replace(update, changes={key: damaged}), signed(update), None)

    def test_wrong_token_cpi_amount_or_position_fails_even_on_rollback(self):
        from scale.foundation import transition as t
        from scale.foundation.extra import replay, signed
        image = t.build("token")
        trial = next(c for c in t.cases("token") if c.name == "rollback previous mint")
        first, second = trial.inner
        self.assertEqual([step[-1][0] for step in trial.inner], [7, 3])
        self.assertEqual(int.from_bytes(second[-1][1:], "little"), 800)
        for trace in ((first,), (first, (0,) + second[1:]), (first, second[:-1] + (bytes(9),))):
            with self.assertRaisesRegex(ValueError, "transfer trace"):
                replay(image, replace(trial, inner=trace), signed(trial), trial.error)

    def test_original_required_and_bound_to_program_id(self):
        from scale.foundation import transition as t
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, framework, _ = t.target("token")
            row = dict(path=path, framework=framework, program_id=str(t.OTHER), topic="tokens/transfer-tokens",
                       elf_bytes=3, elf_sha256=t.extra.sha256(b"elf").hexdigest())
            inv = root / "foundation.json"
            inv.write_text(json.dumps(dict(commit=t.extra.COMMIT, rows=[row])), encoding="utf8")
            file = root / (path + ".so")
            file.parent.mkdir(parents=True)
            with self.assertRaises(FileNotFoundError):
                t.extra.run_examples(["token"], t.target, t.compare, inv, root)
            file.write_bytes(b"elf")
            with self.assertRaisesRegex(ValueError, "unmatched upstream image"):
                t.extra.run_examples(["token"], t.target, t.compare, inv, root)
