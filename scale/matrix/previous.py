"""Read only a bounded JSON member from a successful run for the previous SHA."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile, BadZipFile

LIMIT = 131072
# First reviewed Lean Core baseline on the consolidated line. Keep the exact
# snapshot from push run 52217890917 even after its Actions artifact expires.
LEAN_BASE = "91d1ab4a3323453bd887d97bff4ce52947aa7fe2"
SNAPSHOT_SHA256 = "7f712536870e49dfe657ebcfdfd5939bf07e822e32e8d402dfe72e6b83f0343b"


def api(url):
    return subprocess.check_output(["gh", "api", url], timeout=30)


def snapshot(archive, sha):
    with ZipFile(BytesIO(archive)) as z:
        info = z.getinfo("snapshot.json")
        if info.file_size > LIMIT:
            raise ValueError("snapshot too large")
        data = json.loads(z.read(info))
    return validate(data, sha)


def validate(data, sha, *, strict=False):
    rows = data["rows"]
    if (not re.fullmatch("[a-f0-9]{40}", sha) or sha == "0" * 40
            or data["revision"] != sha or [r["number"] for r in rows] != list(range(1, 51))):
        raise ValueError("incorrect revision or coverage")
    for row in rows:
        if (type(row["number"]) is not int or not re.fullmatch("[0-9a-f]{64}", row["fixture"])
                or any(type(row[k]) is not int or not 0 <= row[k] < 2**63
                       for k in ("test_bytes", "test_ok", "test_fail"))):
            raise ValueError("invalid previous run")
        if "costs" in row:
            check_costs(row, row["costs"])
        elif strict:
            raise ValueError(f"missing per-case costs for workload {row['number']}")
    if strict and (sum(len(r["costs"]) for r in rows[:-1]) != 278 or len(rows[-1]["costs"]) != 830):
        raise ValueError("expected 278 local and 830 Lean Core case costs")
    if strict and sha == LEAN_BASE and data != pinned():
        raise ValueError("report differs from pinned matrix snapshot")
    return data


def pinned():
    raw = Path(__file__).with_name("baseline.json").read_text(encoding="utf8")
    if sha256(raw.encode()).hexdigest() != SNAPSHOT_SHA256:
        raise ValueError("changed pinned matrix snapshot")
    return json.loads(raw)


def check_costs(row, costs):
    if (not isinstance(costs, list) or not costs
            or any(type(x) is not int or not 0 <= x < 2**63 for x in costs)
            or sum(costs) != row["test_ok"] + row["test_fail"]):
        raise ValueError("invalid previous case costs")


def with_costs(data, archive):
    """Read older reports without extracting files or executing previous code."""
    with ZipFile(BytesIO(archive)) as z:
        info = z.getinfo("matrix.json")
        if info.file_size > 4 * 1024 * 1024:
            raise ValueError("report too large")
        full = json.loads(z.read(info))
    if full["revision"] != data["revision"] or full["errors"]:
        raise ValueError("wrong or incomplete report")
    for row, detail in zip(data["rows"], full["rows"], strict=True):
        if any(row[k] != detail[k] for k in ("number", "fixture", "test_ok", "test_fail")):
            raise ValueError("incorrect case identity")
        row["costs"] = [c["test_cu"] for c in detail["cases"]]
        check_costs(row, row["costs"])
    return data


def previous(repo, sha):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch("[a-f0-9]{40}", sha):
        return
    if sha == "0" * 40:
        return
    if sha == LEAN_BASE:
        return pinned()
    base = f"repos/{repo}/actions"
    runs = json.loads(api(f"{base}/workflows/program-matrix.yml/runs?event=push&head_sha={sha}&status=success"))
    for run in runs["workflow_runs"][:5]:
        if run["head_sha"] != sha or run["event"] != "push":
            continue
        url = f"{base}/runs/{int(run['id'])}/artifacts"
        artifacts = json.loads(api(url))["artifacts"]
        for artifact in artifacts:
            if (artifact["name"] == "matrix-snapshot-" + sha and not artifact["expired"]
                    and artifact["size_in_bytes"] <= LIMIT):
                data = snapshot(api(f"{base}/artifacts/{int(artifact['id'])}/zip"), sha)
                if "costs" not in data["rows"][0]:
                    for other in artifacts:
                        if (other["name"] == "rootbit-50-" + sha and not other["expired"]
                                and other["size_in_bytes"] <= 1024 * 1024):
                            with_costs(data, api(f"{base}/artifacts/{int(other['id'])}/zip"))
                            break
                print("Previous revision", sha, "rows with costs",
                      sum("costs" in row for row in data["rows"]))
                return data


if __name__ == "__main__":
    try:
        prior = previous(sys.argv[1], sys.argv[2])
        if prior:
            Path(sys.argv[3]).write_text(json.dumps(prior))
        else:
            print("No successful snapshot for prior SHA.")
    except (OSError, LookupError, ValueError, TypeError, subprocess.SubprocessError, BadZipFile):
        print("::warning::Previous report unavailable.")
