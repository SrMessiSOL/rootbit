"""Offline tests for the trusted maintainer workflow. No GitHub requests."""
import re
import textwrap
import unittest
from pathlib import Path


def policy():
    src = (Path(__file__).resolve().parents[1] / 'workflows/greptile.yml').read_text()
    block = textwrap.dedent(src.split("python3 - <<'PY'\n", 1)[1].rsplit('\n          PY', 1)[0])
    compile(block, 'greptile.yml', 'exec')
    env = dict(repo='SrMessiSOL/rootbit', re=re)
    exec(block[block.index('bots = '):block.index('heads = ')], env)
    return env['approved']


approved = policy()
SHA = 'a' * 40
APP = 867647
NOW = '2026-12-21T22:40:00Z'
BODY = (f'<h2>Confidence Score: 5/5</h2>\n'
        f'<sub>Reviews (2) · Last reviewed commit: [title](https://github.com/srmessisol/rootbit/commit/{SHA})'
        ' · [Reviewed by Greptile v6](https://www.greptile.com/)</sub>')
COMMENT = dict(id=1, updated_at=NOW, user=dict(type='Bot', id=165735046),
               performed_via_github_app=dict(id=APP), body=BODY)
RUN = dict(id=1, app=dict(id=APP), name='Greptile Review', status='completed',
           conclusion='success', head_sha=SHA, started_at=NOW, completed_at=NOW,
           pull_requests=[dict(number=26)])


class Policy(unittest.TestCase):
    def test_verified_pair(self):
        self.assertTrue(approved([COMMENT], [RUN], SHA, 26))

    def test_missing(self):
        self.assertFalse(approved([], [RUN], SHA, 26))
        self.assertFalse(approved([COMMENT], [], SHA, 26))

    def test_origin(self):
        for override in [dict(user=dict(type='User', id=165735046)),
                         dict(user=dict(type='Bot', id=9)),
                         dict(performed_via_github_app=None),
                         dict(performed_via_github_app=dict(id=3187738)),
                         dict(updated_at='2026-12-20T00:00:00Z')]:
            with self.subTest(override=override):
                self.assertFalse(approved([COMMENT | override], [RUN], SHA, 26))

    def test_exact_summary(self):
        for text in (BODY.replace('5/5','4/5'), BODY.replace('5/5','5/50'),
                     BODY.replace(SHA,'b'*40), BODY.replace('rootbit','other'),
                     BODY + BODY, BODY.replace(' v6',' v7'), BODY.replace(SHA,SHA[:12])):
            with self.subTest(body=text):
                self.assertFalse(approved([COMMENT | dict(body=text)], [RUN], SHA, 26))

    def test_current_check(self):
        for override in (dict(app=dict(id=1)), dict(head_sha='b'*40), dict(status='in_progress'),
                         dict(conclusion='skipped'), dict(conclusion='failure'),
                         dict(pull_requests=[]), dict(pull_requests=[dict(number=2)])):
            with self.subTest(override=override):
                self.assertFalse(approved([COMMENT], [RUN | override], SHA, 26))

    def test_newer_results(self):
        later = COMMENT | dict(id=2, body=BODY.replace('5/5','3/5'))
        self.assertFalse(approved([later, COMMENT], [RUN], SHA, 26))
        self.assertFalse(approved([COMMENT], [RUN | dict(id=2,status='in_progress'), RUN], SHA, 26))


if __name__ == '__main__':
    unittest.main()
