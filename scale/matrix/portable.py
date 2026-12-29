"""Isolate two opt-in lowerings on the 49 local word-proof controls."""
import argparse
import json
from pathlib import Path

from rb import ir
from rb.compiler import compile_program
from scale.matrix.predicates import IDS, check_inventory
from scale.matrix.run import ROOT, digest, inputs, measure_pair, require, summarize


OPTIONS = dict(compact_math=True, register_alloc=True, typed_ranges=True, word_proofs=True)
PROFILES = dict(prefix_loops=dict(prefix_loops=True), packed_loads=dict(packed_loads=True),
                combined=dict(prefix_loops=True, packed_loads=True),
                wide_ratio=dict(wide_ratio=True), tail_zero=dict(tail_zero=True),
                all_options=dict(prefix_loops=True, packed_loads=True, wide_ratio=True, tail_zero=True))


def measure_one(program):
    require(__debug__, "enable assertions for signed account checks")
    source = (ROOT / program.path).read_bytes()
    blob = ir.encode(source.decode("utf8"))
    base = compile_program(blob, **OPTIONS)[0]
    profiles, seen = {}, {}
    control = None
    for name, flags in PROFILES.items():
        image = compile_program(blob, **OPTIONS, **flags)[0]
        entry = profiles[name] = dict(bytes=len(image), sha256=digest(image), slower=0, max_increase=0)
        if image == base:
            entry.update(status="identical")
        elif image in seen:
            # Reuse only within this source, cases and exact image.
            entry.update(profiles[seen[image]], status="reused", reused_from=seen[image])
        else:
            pair = summarize(measure_pair(program, source, (base, image), {}))
            identity = pair["fixture"], [c["base_cu"] for c in pair["cases"]]
            if control is None:
                control = identity
            require(control == identity, "different transaction or control across profiles")
            entry.update(status="replayed", cases=pair["cases"], fixture=pair["fixture"],
                         slower=pair["slower"], max_increase=pair["max_increase"])
            seen[image] = name
    return dict(number=program.number, name=program.name, path=program.path,
                source_sha256=digest(source), ir_sha256=digest(blob),
                base_bytes=len(base), base_sha256=digest(base), profiles=profiles)


def report(rows):
    check_inventory(rows)
    totals = {}
    for name in PROFILES:
        variants = [r["profiles"][name] for r in rows]
        changed = [p for p in variants if p["status"] != "identical"]
        cases = [c for p in changed for c in p["cases"]]
        totals[name] = dict(
            identical=sum(p["status"] == "identical" for p in variants),
            replayed=sum(p["status"] == "replayed" for p in variants),
            reused=sum(p["status"] == "reused" for p in variants),
            base_bytes=sum(r["base_bytes"] for r in rows),
            test_bytes=sum(p["bytes"] for p in variants),
            smaller=sum(p["bytes"] < r["base_bytes"] for r, p in zip(rows, variants)),
            larger=sum(p["bytes"] > r["base_bytes"] for r, p in zip(rows, variants)),
            slower=sum(p["slower"] for p in variants),
            max_increase=max(p["max_increase"] for p in variants))
        for success, label in ((True, "accepted"), (False, "rejected")):
            group = [c for c in cases if c["success"] == success]
            totals[name][label] = dict(cases=len(group), faster=sum(c["test_cu"] < c["base_cu"] for c in group),
                                       base_cu=sum(c["base_cu"] for c in group),
                                       test_cu=sum(c["test_cu"] for c in group))
    return dict(options=OPTIONS, profiles=PROFILES, totals=totals, rows=rows)


def markdown(data):
    lines = ["### Loop, field, arithmetic and zero-fill policies on 49 local programs", "",
             "Each control is the word-proof candidate from the main matrix. "
             "Identical means byte-for-byte ELF equality. Only distinct changed images need "
             "a new signed replay against the control and the state and error oracle. "
             "Reuse is limited to the same program and inputs. This diagnostic excludes "
             "linked programs and leaves the main comparison unchanged.", "",
             "| Option | Identical | Replayed | Reused | Smaller | Larger | Slower cases | Worst extra CU |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, t in data["totals"].items():
        lines.append(f'| {name} | {t["identical"]} | {t["replayed"]} | {t["reused"]} | '
                     f'{t["smaller"]} | {t["larger"]} | {t["slower"]} | {t["max_increase"]} |')
    lines += ["", "ELF bytes include all 49 programs. CU totals cover changed images only. "
              "Rows can reuse the same replay, so do not add them together.", "",
              "| Option | ELF bytes | Accepted cases | Accepted CU | Rejected cases | Rejected CU |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name, t in data["totals"].items():
        ok, bad = t["accepted"], t["rejected"]
        lines.append(f'| {name} | {t["base_bytes"]} to {t["test_bytes"]} | {ok["cases"]} | '
                     f'{ok["base_cu"]} to {ok["test_cu"]} | {bad["cases"]} | '
                     f'{bad["base_cu"]} to {bad["test_cu"]} |')
    lines += ["", "Each variant shows its status and ELF bytes. See portable.json for hashes and signed replays.",
              "", "| Workload | Control bytes | " + " | ".join(PROFILES) + " |",
              "| --- | ---: |" + " --- |" * len(PROFILES)]
    for row in data["rows"]:
        columns = [f'{row["number"]} {row["name"]}', str(row["base_bytes"])]
        columns += [f'{p["status"]} {p["bytes"]}' for p in row["profiles"].values()]
        lines.append("| " + " | ".join(columns) + " |")
    return "\n".join(lines) + "\n"


def save(out, rows):
    data = report(rows)
    out.mkdir(exist_ok=True, parents=True)
    (out / "portable.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    (out / "portable.md").write_text(markdown(data), encoding="utf8")
    if any(t["larger"] or t["slower"] for t in data["totals"].values()):
        raise SystemExit("Local profile regression. See portable.json for individual comparisons.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    save(parser.parse_args().out, [measure_one(p) for p in inputs(set(IDS))])
