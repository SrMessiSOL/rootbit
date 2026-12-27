"""The promise inventory must preserve the measured image and its scope."""
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scale.matrix import promises


class PromiseInventory(unittest.TestCase):
    def test_physical_lines_and_shared_core_handler(self):
        with TemporaryDirectory() as tmp, patch.object(promises.lean, "check_port") as check:
            port = Path(tmp).resolve()
            base = port / "lean_core"
            base.mkdir()
            (base / "check.py").write_text(
                'def compile_core():\n    files = [(8, "shared.root"), (24, "shared.root")]\n'
                '    raise AssertionError("must not execute")\n', encoding="utf8")
            (base / "shared.root").write_bytes(b"# shared\r\n\r\naccept")
            (base / "unused.root").write_bytes(b"unused\n")
            files = promises.core_sources(port)
            check.assert_called_once_with(port)
            self.assertEqual([f["lines"] for f in files], [3])
            self.assertEqual(promises.core_sources(None), [])

    def test_missing_implementation_and_many_matches_never_imply_proof(self):
        row = dict(name="external", success=386, rejected=444, implementation=[], contracts=[])
        totals = promises.summarize([row])
        self.assertIsNone(row["implementation_lines"])
        self.assertEqual(totals["missing_sources"], ["external"])
        self.assertEqual(totals["declared"], 0)
        self.assertEqual(set(row["claims"].values()), {"undeclared"})
        row["contracts"] = [dict(claims={"OnlyIf": "proved"})]
        with self.assertRaisesRegex(ValueError, "incomplete proof"):
            promises.summarize([row])

    def test_companion_does_not_transfer_even_for_identical_bytes(self):
        with TemporaryDirectory() as tmp, patch.object(promises, "ROOT", Path(tmp).resolve()):
            root = promises.ROOT
            folder = root / "promises"
            folder.mkdir()
            source = root / "a.root"
            source.write_bytes(b"program a\n")
            (folder / "a.root").write_bytes(source.read_bytes())
            spec = folder / "a.promise"
            spec.write_bytes(b"source a.root\n")
            image = b"test image"
            row = dict(name="a", implementation=[promises.file_info(source, "a.root")],
                       elf_sha256=sha256(image).hexdigest(), contracts=[])

            def certify(path, **changes):
                proof = dict(status="proved", source_sha256=sha256(source.read_bytes()).hexdigest(),
                             promise_sha256=sha256(path.read_bytes()).hexdigest(), elf_sha256=row["elf_sha256"],
                             claims=dict.fromkeys(promises.OBLIGATIONS, "proved"), scope="test only")
                return image, dict(proof, **changes)

            others = promises.attach([row], folder, certify)
            self.assertEqual(promises.summarize(others)["declared"], 1)
            self.assertEqual(promises.summarize([row])["declared"], 0)
            spec.write_bytes(b"source ../a.root\n")
            for delta in (dict(status="unknown"), dict(claims={"OnlyIf": "proved"}),
                          dict(source_sha256="wrong"), dict(promise_sha256="stale"),
                          dict(elf_sha256="other"), dict(scope="")):
                with self.subTest(delta=delta), self.assertRaises(ValueError):
                    promises.attach([row], folder, lambda p: certify(p, **delta))
            with self.assertRaises(ValueError):
                promises.attach([row], folder, lambda p: (b"different", certify(p)[1]))
            with self.assertRaises(ValueError):
                promises.attach([dict(row, elf_sha256="different")], folder, certify)
            self.assertEqual(row["contracts"], [])
            (folder / "b.promise").write_bytes(b"source ../a.root\n# another promise\n")
            self.assertFalse(promises.attach([row], folder, certify))
            info = promises.summarize([row])
            self.assertEqual((info["declared"], info["implementation_lines"], info["promise_lines"]), (1, 1, 3))
            self.assertEqual(set(row["claims"].values()), {"proved"})

    def test_property_alone_and_alongside_full_contract(self):
        with TemporaryDirectory() as tmp, patch.object(promises, "ROOT", Path(tmp).resolve()):
            root = promises.ROOT
            folder = root / "promises"
            folder.mkdir()
            rows = []
            for name in ("a", "b"):
                path = root / f"{name}.root"
                path.write_text(f"program {name}\n", encoding="utf8")
                rows.append(dict(name=name, implementation=[promises.file_info(path, path.name)],
                                 elf_sha256=sha256(name.encode()).hexdigest(), contracts=[]))
                (folder / f"{name}.property").write_text(f"source ../{name}.root\nwhen x == y\n", encoding="utf8")
            (folder / "a.promise").write_bytes(b"source ../a.root\n")

            def certify(path):
                checks = promises.CONDITIONAL if path.suffix == ".property" else promises.OBLIGATIONS
                src = (root / f"{path.stem}.root").read_bytes()
                image = path.stem.encode()
                return image, dict(status="proved", scope="test only", claims=dict.fromkeys(checks, "proved"),
                                   elf_sha256=sha256(image).hexdigest(), source_sha256=sha256(src).hexdigest(),
                                   promise_sha256=sha256(path.read_bytes()).hexdigest())

            self.assertFalse(promises.attach(rows, folder, certify))
            info = promises.summarize(rows)
            self.assertEqual((info["declared"], info["conditional_rows"], info["conditional_only"]), (1, 2, 1))
            self.assertEqual((info["implementation_lines"], info["promise_lines"], info["property_lines"]), (2, 1, 4))
            self.assertEqual(set(rows[1]["claims"].values()), {"undeclared"})
            self.assertEqual(rows[1]["partial_properties"][0]["claims"], {"ConditionalEffect": "proved"})
            rows[1]["elf_sha256"] = "other"
            with self.assertRaisesRegex(ValueError, "unbound promise b.property"):
                promises.attach(rows, folder, certify)

    @unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
    def test_partial_or_mixed_matrix(self):
        matrix = dict(rows=[dict(number=i) for i in range(1, 51)], errors={}, schema=1, revision="current")
        with self.assertRaisesRegex(ValueError, "50 ordered"):
            promises.inventory(dict(matrix, rows=matrix["rows"][:-1]), {}, None)
        with self.assertRaisesRegex(ValueError, "50 ordered"):
            promises.inventory(dict(matrix, errors={"archive": "missing"}), {}, None)
        with self.assertRaisesRegex(ValueError, "revision"):
            promises.inventory(matrix, dict(revision="other", control_report={}), None)

    @unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
    def test_changed_receipt_fails_even_when_totals_match(self):
        from scale.matrix import run
        first = next(run.inputs({1}))
        row = run.summarize(run.measure(first))
        row.update(promises.coverage(row))
        row["cases"][0]["state_sha256"] = "0" * 64
        matrix = dict(schema=1, revision="sample", errors={},
                      rows=[row, *(dict(number=i) for i in range(2, 51))])
        with patch.object(promises.lean, "matrix_row", return_value={}):
            with self.assertRaisesRegex(ValueError, "evidence mismatch at row 1"):
                promises.inventory(matrix, {}, None)
