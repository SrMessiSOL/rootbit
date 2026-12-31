"""The cross-program gate must reject a changed oracle, receipt or cost."""
from copy import deepcopy
from unittest import TestCase
from tools.generalization_matrix import SUITES, compare


def fixture():
    reports = {}
    for name, (count, _) in SUITES.items():
        cases = [dict(label=str(i), error=None if i % 2 else 11,
                      state_sha256="state", fee=5000) for i in range(count)]
        for row in cases:
            row["profiles" if name == "token_transfer" else "cu"] = {"standard": 5}
            if name == "token_transfer":
                row["rootbit_cu"] = 5
        reports[name] = dict(builds={"standard": dict(elf_bytes=200, sha256="old", options={})},
                             cases=cases)
    return dict(revision="old", solver="pin", vm="pin", oracle_sha256={"model": "pin"},
                reports=reports)


class Generality(TestCase):
    def test_changed_receipt_rejected_even_with_better_cost(self):
        old = fixture()
        new = deepcopy(old)
        self.assertEqual(compare(old, new)["status"], "passed")
        row = new["reports"]["governance"]["cases"][0]
        row.update(state_sha256="wrong", cu={"standard": 1})
        result = compare(old, new, mode="nonregression")
        self.assertEqual(result["status"], "failed")
        self.assertTrue(any("changed receipt" in x for x in result["differences"]))

    def test_one_regression_not_hidden_by_aggregate_gain(self):
        old = fixture()
        new = deepcopy(old)
        rows = new["reports"]["lending"]["cases"]
        rows[0]["cu"]["standard"] = 6
        rows[1]["cu"]["standard"] = 1
        self.assertEqual(compare(old, new, mode="nonregression")["status"], "failed")

    def test_identical_and_optimization_policies_separate(self):
        old = fixture()
        new = deepcopy(old)
        new["reports"]["lending"]["builds"]["standard"]["sha256"] = "new"
        self.assertEqual(compare(old, new)["status"], "failed")
        self.assertEqual(compare(old, new, mode="nonregression")["status"], "passed")

    def test_unfrozen_or_missing_cases_rejected(self):
        old = fixture()
        new = deepcopy(old)
        new["oracle_sha256"]["model"] = "different"
        with self.assertRaisesRegex(ValueError, "oracle_sha256"):
            compare(old, new)
        new = deepcopy(old)
        new["reports"]["token_transfer"]["cases"].pop()
        with self.assertRaisesRegex(ValueError, "inventory"):
            compare(old, new)

    def test_duplicate_case_and_missing_profile_rejected(self):
        old = fixture()
        new = deepcopy(old)
        rows = new["reports"]["governance"]["cases"]
        rows[1] = deepcopy(rows[0])
        with self.assertRaisesRegex(ValueError, "duplicated case"):
            compare(old, new)
        new = deepcopy(old)
        new["reports"]["token_transfer"]["builds"].clear()
        with self.assertRaisesRegex(ValueError, "profile inventory"):
            compare(old, new)
