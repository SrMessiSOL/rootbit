import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rb import style


class Style(unittest.TestCase):
    def test_roundtrip(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/'demo.root'
            p.write_text('program  demo  \naccept\n')
            self.assertEqual(style.run(['fmt','--check',str(p)]),1)
            self.assertEqual(style.run(['fmt',str(p)]),0)
            self.assertEqual(p.read_text(),'program demo\naccept\n')
            self.assertEqual(style.run(['lint','--json',str(p)]),0)
            self.assertEqual(style.run(['fmt','--check',str(p)]),0)

    def assert_link_rejected(self, link):
        for operation in ('fmt', 'lint'):
            with self.subTest(operation=operation), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(style.run([operation, str(link)]), 1)
                self.assertIn('RB001 expected a regular .root source', output.getvalue())

    def test_link_guard(self):
        # Exercise the refusal path even where creating real symlinks is restricted.
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'link.root'
            original = b'program  demo  \naccept\n'
            path.write_bytes(original)
            with patch.object(Path, 'is_symlink', autospec=True, return_value=True) as probe:
                self.assert_link_rejected(path)
                probe.assert_called_with(path)
            self.assertEqual(path.read_bytes(), original)

    def test_file_symlink(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'demo.root'
            original = b'program  demo  \naccept\n'
            target.write_bytes(original)
            link = target.with_name('link.root')
            try:
                link.symlink_to(target)
            except OSError as exc:
                if (os.name == 'nt' and getattr(exc, 'winerror', None) == 1314
                        and os.environ.get('ROOTBIT_ALLOW_MISSING_SYMLINK') == '1'):
                    self.skipTest('WinError 1314 creating a file symlink. Native coverage outstanding.')
                raise
            self.assertTrue(link.is_symlink())
            self.assert_link_rejected(link)
            self.assertTrue(link.is_symlink())
            self.assertTrue(link.samefile(target))
            self.assertEqual(target.read_bytes(), original)

    def test_notes(self):
        self.assertEqual([n[1] for n in style.lint('\taccept  ')],['RB101','RB102'])
        self.assertEqual(style.formatted('  # x   y'),'# x   y\n')
