"""A different proof, ELF or signed fixture cannot inherit the baseline status."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and Z3")
class PromiseCosts(unittest.TestCase):
    def test_both_images_and_identical_claims(self):
        from scale.matrix import promise_costs as costs, promises, run
        program = next(run.inputs({1}))
        spec = costs.ROOT / "scale/promises/counter.promise"
        measured = run.summarize(run.measure(program))
        _, proof = costs.certify(spec)
        contract = dict(promises.file_info(spec, spec.relative_to(costs.ROOT).as_posix()),
                        scope=proof["scope"], claims=proof["claims"])
        row = {k: measured[k] for k in ("fixture", "success", "rejected")}
        row.update(implementation=[promises.file_info(costs.ROOT / program.path, program.path)],
                   elf_sha256=measured["test_sha256"], contracts=[contract], partial_properties=[])
        result = costs.replay(program, row, [spec])
        self.assertEqual(result["base_sha256"], row["elf_sha256"])
        self.assertEqual(result["verification"]["both_profiles"], [contract])
        self.assertEqual(result["cases"][0]["tx_sha256"], measured["cases"][0]["tx_sha256"])
        with self.assertRaisesRegex(ValueError, "different measured ELF"):
            costs.replay(program, dict(row, elf_sha256="other"), [spec])
        with self.assertRaisesRegex(ValueError, "fixture drift"):
            costs.replay(program, dict(row, fixture="other"), [spec])

        real = costs.certify

        def changed(path, *, compact):
            image, evidence = real(path, compact=compact)
            if compact:
                evidence["claims"] = {"ConditionalEffect": "proved"}
            return image, evidence

        with patch.object(costs, "certify", changed), self.assertRaisesRegex(ValueError, "proof drift"):
            costs.replay(program, row, [spec])

    def test_all_declarations_but_one_measurement_per_workload(self):
        from scale.matrix import promise_costs as costs
        with TemporaryDirectory() as tmp, patch.object(costs, "ROOT", Path(tmp).resolve()):
            programs = list(costs.inputs(set(costs.IDS)))
            rows = [dict(number=p.number, name=p.name, contracts=[], partial_properties=[]) for p in programs]
            rows.append(dict(number=50, contracts=[], partial_properties=[]))
            data = dict(schema=1, rows=rows)
            folder = costs.ROOT / "scale/promises"
            folder.mkdir(parents=True)
            for i, name, kind in ((0, "a.promise", "contracts"), (0, "b.property", "partial_properties"),
                                  (1, "c.property", "partial_properties")):
                (folder / name).write_text(f"source ../../{programs[i].path}\n", encoding="utf8")
                rows[i][kind].append(dict(path=f"scale/promises/{name}"))
            (folder / "d.promise").write_text("source d.root\n", encoding="utf8")
            selected = costs.declared(data)
            self.assertEqual([(p.number, len(paths)) for p, r, paths in selected], [(1, 2), (2, 1)])
            rows[0]["partial_properties"].clear()
            with self.assertRaisesRegex(ValueError, "declarations"):
                costs.declared(data)

    def test_show_individual_cost_increase_even_if_totals_drop(self):
        from scale.matrix import promise_costs as costs
        row = dict(number=1, name="example", verification=dict(both_profiles=[dict(claims={"Effect": "proved"})]),
                   base_bytes=90, test_bytes=106, success=1, rejected=1, base_ok=70, test_ok=55,
                   base_fail=20, test_fail=23, slower=1, max_increase=3,
                   cases=[dict(label="ok", success=True, base_cu=70, test_cu=55),
                          dict(label="bad", success=False, base_cu=20, test_cu=23)])
        total = dict(costs.totals([row]), identical=0, conditional_only=0)
        output = costs.markdown(dict(totals=total, rows=[row]))
        self.assertIn("example grew by 16 bytes", output)
        self.assertIn("example, bad used 3 extra CU", output)
