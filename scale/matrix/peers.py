"""Replay the five pinned full-length peer builds against checked Rootbit."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path

from . import equivalence as eq


REQUIRED = ("rust", "c", "crust", "pinocchio", "assembly")
PER_OP = 10_000


def load_peer(artifacts, key, ref):
    path = artifacts / ref["path"]
    image = path.read_bytes()
    digest = sha256(image).hexdigest()
    if len(image) != ref["size"] or digest != ref["sha256"]:
        raise ValueError(f"{key} ELF identity mismatch. Expected {ref['size']} bytes "
                         f"{ref['sha256']}, got {len(image)} bytes {digest}")
    return image


def check_costs(key, live, archived):
    if len(live) != len(archived):
        raise ValueError(f"{key} incomplete CU replay")
    for pos, (actual, expected) in enumerate(zip(live, archived)):
        if actual != expected:
            op, case = divmod(pos, PER_OP)
            raise ValueError(f"{key} operation {op + 1} case {case} used "
                             f"{actual} CU, archive records {expected}")


def replay(artifacts, vectors):
    labels, refs, digest = eq.references()
    payload = eq.checked(vectors.read_bytes(), digest, "full input")
    images = {k: load_peer(artifacts, k, refs[k]) for k in REQUIRED}
    versions = (artifacts / "versions.txt").read_text(encoding="utf-8")
    archived = eq.archive(refs, PER_OP)
    source = (eq.COMPARE / "full.root").read_text()
    typed = eq.typed_source(source)
    candidates = eq.images(source, typed, refs, None)
    current = next(image for key, _, image in candidates if key == "current")
    baseline = eq.simulate("current", current, payload, PER_OP)
    rows = {}
    for key, image in (("current", current), *images.items()):
        if key == "current":
            costs, name = baseline, "Rootbit v4 checked"
        else:
            costs = eq.simulate(key, image, payload, PER_OP)
            check_costs(key, costs, archived[key])
            name = refs[key]["name"]
            print(f"{name} reproduced all {len(costs):,} CU values", flush=True)
        rows[key] = dict(name=name, size=len(image), sha256=sha256(image).hexdigest(),
                         aggregate=eq.metrics(baseline, costs),
                         operations={op: eq.metrics(baseline[i:i+PER_OP], costs[i:i+PER_OP])
                                     for op, i in zip(labels, range(0, len(costs), PER_OP), strict=True)})
    return dict(inputs_sha256=digest, typed_sha256=sha256(typed.encode()).hexdigest(),
                archive_cu_sha256=eq.RAW_SHA, solders=version("solders"),
                toolchain=versions.splitlines(), builds=rows)


def markdown(result):
    lines = ["# Finance replay from rebuilt programs", "",
             "Each ELF ran on 140,000 successful inputs. Each peer reproduced its pinned "
             "ELF and every archived CU measurement. Counts compare Rootbit against each row. "
             "Crust uses a dedicated finance backend. Rejections and settlement are outside this replay.", "",
             "| Live build | ELF bytes | Mean CU | p95 | Max | Rootbit lower | Equal | Rootbit higher |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for key, row in result["builds"].items():
        m = row["aggregate"]
        paired = ("- | - | -" if key == "current" else
                  f"{m['current_wins']:,} | {m['ties']:,} | {m['current_losses']:,}")
        lines.append(f"| {row['name']} | {row['size']:,} | {m['mean']:,.3f} | "
                     f"{m['p95']:,} | {m['maximum']:,} | {paired} |")
    lines += ["", "See peers.json for toolchains, executable digests and per-operation results.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--vectors", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.artifacts, args.vectors)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "peers.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (args.out / "peers.md").write_text(markdown(result), encoding="utf-8")
    print(markdown(result))
