"""Callee, rollback and authority checks for two scoped Anchor handlers."""
from dataclasses import replace
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders"), "requires the Foundation VM dependencies")
class CallbackTests(unittest.TestCase):
    def test_replay_signed_calls_and_late_errors(self):
        from scale.foundation import anchor_callbacks as cb, extra
        for name, total, inner in (("hand", 14, 7), ("switch", 12, 0)):
            # A local model exercises the unit test. The matrix must use upstream Lever.
            deps = ((cb.LEVER, extra.build("lever")),) if name == "hand" else ()
            cases = list(cb.cases(name))
            self.assertEqual(len(cases), total)
            self.assertEqual(sum(c.error is None for c in cases), 3)
            self.assertEqual(sum(len(c.inner) for c in cases), inner)
            self.assertEqual(sum(c.error is not None and len(c.calls) > 1 for c in cases), 3)
            base, compact = cb.build(name), cb.build(name, compact_scan=True)
            self.assertLess(len(compact), len(base))
            for trial in cases:
                tx = extra.signed(trial)
                costs = [extra.replay(image, trial, tx, trial.error, dependencies=deps) for image in (base, compact)]
                self.assertLessEqual(costs[1], costs[0])

    def test_missing_lever_or_omitted_pre_rollback_cpi_fails(self):
        from scale.foundation import anchor_callbacks as cb, extra
        with self.assertRaisesRegex(ValueError, "original Lever"):
            cb.compare("hand", b"")
        trial = next(c for c in cb.hand_cases() if c.error and c.inner)
        with self.assertRaisesRegex(ValueError, "transfer trace"):
            extra.replay(cb.build("hand"), replace(trial, inner=()), extra.signed(trial), trial.error,
                         dependencies=((cb.LEVER, extra.build("lever")),))

    def test_coverage_requires_the_same_lever_as_the_inventory(self):
        from scale.foundation import anchor_callbacks as cb, extra, coverage
        peers = [dict(path=str(i), elf_bytes=100, elf_sha256="original", framework="anchor")
                 for i in range(coverage.COUNTS["anchor"])]
        peers[0]["path"] = cb.HAND
        peers[1].update(path=extra.target("lever")[0], program_id=str(cb.LEVER))
        row = dict(path=cb.HAND, cases=[{}], upstream_sha256="original", upstream_bytes=100)
        args = "anchor", dict(commit=coverage.COMMIT, rows=peers), {"transition": dict(commit=coverage.COMMIT, rows=[row])}
        with self.assertRaisesRegex(ValueError, "dependency"):
            coverage.inventory(*args)
        row["dependency"] = {k: peers[1][k] for k in ("path", "program_id", "elf_bytes", "elf_sha256")}
        self.assertEqual(coverage.inventory(*args)[cb.HAND], "signed ABI")
        row["dependency"]["elf_sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "dependency"):
            coverage.inventory(*args)
