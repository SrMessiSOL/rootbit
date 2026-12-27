"""Read only a bounded JSON member from a successful run for the previous SHA."""
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile, BadZipFile

LIMIT = 65536


def api(url):
    return subprocess.check_output(["gh", "api", url], timeout=30)


def snapshot(archive, sha):
    with ZipFile(BytesIO(archive)) as z:
        info = z.getinfo("snapshot.json")
        if info.file_size > LIMIT:
            raise ValueError("snapshot too large")
        data = json.loads(z.read(info))
    rows = data["rows"]
    if data["revision"] != sha or [r["number"] for r in rows] != list(range(1, 51)):
        raise ValueError("incorrect revision or coverage")
    for row in rows:
        if (not re.fullmatch("[0-9a-f]{64}", row["fixture"])
                or any(type(row[k]) is not int or not 0 <= row[k] < 2**63
                       for k in ("test_bytes", "test_ok", "test_fail"))):
            raise ValueError("invalid previous run")
    return data


def previous(repo, sha):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch("[a-f0-9]{40}", sha):
        return
    if sha == "0" * 40:
        return
    base = f"repos/{repo}/actions"
    runs = json.loads(api(f"{base}/workflows/program-matrix.yml/runs?event=push&head_sha={sha}&status=success"))
    for run in runs["workflow_runs"][:5]:
        if run["head_sha"] != sha or run["event"] != "push":
            continue
        url = f"{base}/runs/{int(run['id'])}/artifacts"
        for artifact in json.loads(api(url))["artifacts"]:
            if (artifact["name"] == "matrix-snapshot-" + sha and not artifact["expired"]
                    and artifact["size_in_bytes"] <= LIMIT):
                return snapshot(api(f"{base}/artifacts/{int(artifact['id'])}/zip"), sha)


if __name__ == "__main__":
    try:
        prior = previous(sys.argv[1], sys.argv[2])
        if prior:
            Path(sys.argv[3]).write_text(json.dumps(prior))
        else:
            print("No successful snapshot for prior SHA. Comparing both profiles locally.")
    except (OSError, LookupError, ValueError, TypeError, subprocess.SubprocessError, BadZipFile):
        print("::warning::Previous report unavailable. Both profiles still run.")
