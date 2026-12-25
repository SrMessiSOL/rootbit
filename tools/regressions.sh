#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 tools/bootstrap.py
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
  python3 - <<'PY'
import unittest
suite = unittest.defaultTestLoader.discover("tests")
result = unittest.TextTestRunner().run(suite)
for test, reason in result.skipped:
    print(f"Unexpected skip: {test}: {reason}")
raise SystemExit(int(not result.wasSuccessful() or bool(result.skipped) or not result.testsRun))
PY
else
  python3 -m unittest discover -s tests
fi
sha256sum --quiet -c tests/fixtures.sha256
