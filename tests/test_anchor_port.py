"""Unified build and observable effects. The Foundation job also runs both upstream ELFs."""
from dataclasses import replace
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders"), "requires the Foundation VM dependencies")
class AnchorPortTests(unittest.TestCase):
    def test_unified_bundles_and_transactions(self):
        from interop.anchor_port import replay as port
        from rb import build_profile
        from scale.foundation import extra

        for name, tags, total, differences in (
            ("visits", [36, 166], 10, 5), ("favorites", [211], 11, 4)
        ):
            image, manifest, adapted = port.builds(name)
            self.assertEqual(manifest["profile"], build_profile.NAME)
            self.assertEqual(manifest["options"], dict(build_profile.DISPATCH))
            self.assertEqual(manifest["elf_sha256"], build_profile.digest(image))
            self.assertEqual([row["tag"] for row in manifest["handlers"]], tags)
            trials = list(port.cases(name))
            self.assertEqual(len(trials), total)
            self.assertEqual(sum(row.error is None for row in trials), 4)
            self.assertEqual(sum(row.peer_error is not None for row in trials), differences)
            self.assertEqual(len({bytes(extra.signed(row)) for row in trials}), total)
            for row in trials:
                with self.subTest(program=name, case=row.name):
                    tx = extra.signed(row)
                    tx.verify()
                    extra.replay(image, row, tx, row.error)
                    error = row.error if row.peer_error is None else row.peer_error
                    extra.replay(adapted, row, tx, error)

    def test_model_detects_missing_effects_even_on_rollback(self):
        from interop.anchor_port import replay as port
        from scale.foundation import extra

        image, _, _ = port.builds("visits")
        cases = {c.name: c for c in port.cases("visits")}
        create = cases["create"]
        with self.assertRaisesRegex(ValueError, "account drift"):
            extra.replay(image, replace(create, changes={}), extra.signed(create), None)
        late = cases["rollback creation and increment"]
        with self.assertRaisesRegex(ValueError, "transfer trace"):
            extra.replay(image, replace(late, inner=()), extra.signed(late), late.error)
