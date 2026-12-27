"""Signed layout comparisons and independent policy controls for profiling."""
from hashlib import sha256
from importlib.util import find_spec
import json
from struct import pack, pack_into
import unittest
from unittest.mock import patch

from rb.layout_choice import UnverifiedLayout, choose_layout
from scale.collections import linked
import test_outline as mixed
from tools.check_bundle import check_bundle


def mixed_replay(image, **policy):
    for i, (tag, arg, words, error, expected) in enumerate(mixed.cases()):
        receipt, cu = mixed.run(image, tag=tag, arg=arg, words=words)
        status, account, _, _ = receipt
        if (status is None) != (error is None) or (error and error not in status):
            raise AssertionError((i, error, status))
        if account.data != pack(f"<{len(expected)}Q", *expected):
            raise AssertionError(("unexpected account state", i))
        yield f"tag-{tag}-{i}", receipt, cu


def checked_mixed(image, **policy):
    check_bundle(mixed.ROUTES, image, numeric=True, **policy)
    return mixed_replay(image, **policy)


def desk_replay(image, **policy):
    check_bundle(linked.ROUTES, image, **policy)
    receipts = []
    costs = linked.replay(image, receipts=receipts)
    for i, (receipt, cu) in enumerate(zip(receipts, costs, strict=True)):
        yield f"desk-{i}", receipt, cu


def calibration_replay(image, **policy):
    # Straight-line checked arithmetic. Round after each product and roll
    # back all five steps on failure, including overflow at the last step.
    top = 1 << 128
    samples = [(0, 0, 1), (5, 3, 0), (top-1, 1, 1), (top-1, 2, 1),
               (top//16, 2, 1), (2**80+17, 47, 13), (97, 2**65+3, 2**63)]
    for i, (initial, factor, scale) in enumerate(samples):
        value, error = initial, False
        for _ in range(5):
            product = value * factor
            if not scale or product >= top:
                value, error = initial, True
                break
            value = product // scale
        words = [part for n in (initial, factor) for part in (n % 2**64, n >> 64)]
        receipt, cu = mixed.run(image, tag=1, arg=scale, words=words)
        status, account, _, _ = receipt
        if (status is not None) != error or (error and "Custom(11)" not in status):
            raise AssertionError((i, error, status))
        if account.data != value.to_bytes(16, "little") + factor.to_bytes(16, "little"):
            raise AssertionError(("unexpected calibration or rollback", i))
        yield f"calibrate-{i}", receipt, cu


def evidence():
    def profile(routes, evaluate, allowance, **options):
        image, report = choose_layout(routes, evaluate, max_extra_cu=allowance,
                                      typed_ranges=True, register_alloc=True, **options)
        winner, = (row for row in report["candidates"] if row["name"] == report["selected"])
        if not winner["eligible"] or sha256(image).hexdigest() != winner["sha256"]:
            raise AssertionError("selected image does not match evidence")
        return report

    calibration = [(1, mixed.calibration("u128"))]
    results = {}
    for label, allowance in (("strict", 0), ("allow_100", 100)):
        results[label] = dict(
            mixed=profile(mixed.ROUTES, checked_mixed, allowance, errors=mixed.ERRORS),
            desk=profile(linked.ROUTES, desk_replay, allowance, long_dispatch=True),
            calibration=profile(calibration, calibration_replay, allowance))
    return results


class LayoutPolicy(unittest.TestCase):
    def choose(self, evaluate, **options):
        # Distinct candidate bytes isolate policy behavior from the backend.
        with patch("rb.layout_choice.bundle", side_effect=[b"abc", b"ab", b"a"]):
            return choose_layout([], evaluate, **options)

    def test_per_case_limit(self):
        def evaluate(image, **policy):
            x, y = {b"abc": (10, 100), b"ab": (10, 90), b"a": (11, 50)}[image]
            return [("commit", b"new", x), ("rollback", b"old", y)]

        strict, report = self.choose(evaluate)
        self.assertEqual(strict, b"ab")
        self.assertFalse(report["candidates"][-1]["eligible"])
        self.assertEqual(self.choose(evaluate, max_extra_cu=1)[0], b"a")

    def test_invalid_or_incomparable_profiles(self):
        rows = [("commit", b"new", 10), ("rollback", b"old", 20)]
        for invalid in ([], rows[:1], rows[::-1], rows + rows,
                        [rows[0], ("rollback", b"changed", 20)]):
            with self.subTest(rows=invalid), self.assertRaises(ValueError):
                self.choose(lambda image, **_: rows if image == b"abc" else invalid)
        for invalid in ([], rows + rows, [("", b"x", 1)], [("commit", None, 10)],
                        [("commit", b"new", 0)], [("commit", b"new", True)],
                        [("commit", b"new", 0.5)], [("commit", b"new")]):
            with self.subTest(rows=invalid), self.assertRaises(ValueError):
                self.choose(lambda *_args, **_kwargs: invalid)
        for limit in (-1, True, 0.5):
            with self.assertRaises(ValueError):
                self.choose(lambda *_args, **_kwargs: rows, max_extra_cu=limit)

    def test_unverified_baseline_and_unexpected_errors_abort(self):
        def unavailable(image, **policy):
            raise UnverifiedLayout("unsupported frame")

        with self.assertRaises(UnverifiedLayout):
            self.choose(unavailable)

        def broken(image, **policy):
            if image != b"abc":
                raise ValueError("receipt failure")
            return [("commit", b"x", 10)]

        with self.assertRaisesRegex(ValueError, "receipt failure"):
            self.choose(broken)


@unittest.skipUnless(mixed.LiteSVM and find_spec("z3"), "install solders and z3-solver")
class SignedProfiles(unittest.TestCase):
    def test_signed_layouts(self):
        report = evidence()
        strict, flexible = report["strict"], report["allow_100"]
        for name, count in (("mixed", 30), ("desk", 17), ("calibration", 7)):
            self.assertEqual(len(strict[name]["cases"]), count)
            self.assertEqual(strict[name]["cases"], flexible[name]["cases"])
            self.assertEqual(strict[name]["selected"], "inline")
        repeated = flexible["mixed"]["candidates"][-1]
        self.assertTrue(repeated["eligible"])
        self.assertEqual(flexible["mixed"]["selected"], "repeated")
        self.assertGreater(repeated["slower"], 0)
        self.assertEqual(flexible["calibration"]["selected"], "repeated")
        before, _, after = flexible["calibration"]["candidates"]
        self.assertLess(after["bytes"], before["bytes"])
        self.assertLessEqual(after["max_increase"], 100)
        self.assertGreater(after["max_increase"], 0)

    def test_both_callers_and_shared_access(self):
        opts = dict(typed_ranges=True, register_alloc=True, outline=True,
                    repeats=True, errors=mixed.ERRORS)
        image = mixed.bundle(mixed.ROUTES, **opts)
        def inspect(binary):
            return check_bundle(mixed.ROUTES, binary, numeric=True, **opts)
        report = inspect(image)
        left, right = [site for h in report["handlers"] for site in h["numeric_sites"]
                       if "callee" in site]
        self.assertEqual(left["pc"], right["pc"])
        self.assertNotEqual(left["call_pc"], right["call_pc"])
        self.assertNotEqual(left["base_pc"], right["base_pc"])
        for pc in (left["call_pc"]-1, right["call_pc"], right["call_pc"]+1,
                   left["guard_pc"], left["pc"]-2, left["pc"]):
            damaged = bytearray(image)
            damaged[120 + pc*8+1] ^= 1
            with self.subTest(pc=pc), self.assertRaisesRegex(ValueError, "unexpected instruction"):
                inspect(bytes(damaged))
        damaged = bytearray(image)
        pack_into("<h", damaged, 120+(left["pc"]+1)*8+2, -8)
        with self.assertRaisesRegex(ValueError, "outside private frame"):
            inspect(bytes(damaged))


if __name__ == "__main__":
    print(json.dumps(evidence(), indent=2))
