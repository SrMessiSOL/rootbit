"""Price sensitivity on one signed creation. Only the local VM meter changes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from solders.compute_budget import ComputeBudget
from solders.litesvm import LiteSVM

from . import pda
from .catalog import COMMIT

PATH = "basics/program-derived-addresses/pinocchio/program"


def measure(peer):
    case = next(pda.cases("pinocchio"))
    def build(**options):
        with patch.dict(pda.OPTIONS, inline_bump=True, **options):
            fields = []
            image = pda.compile_visits("pinocchio", fields)
            if not fields:
                raise ValueError("missing linked increment check")
            return image

    images = {"reference": peer, "inline": build(), "scan": build(compact_scan=True),
              "combined": build(compact_scan=True, packed_loads=True)}
    expected = None
    def replay():
        nonlocal expected
        costs = {}
        for name, image in images.items():
            receipt, cu = pda.execute(image, "pinocchio", **case)
            if expected is None:
                expected = receipt
            if receipt != expected:
                raise ValueError(("PDA result changed", name))
            costs[name] = cu
        return costs

    ordinary = replay()
    if ordinary != replay():
        raise ValueError("unstable creation replay")
    # Vary a price, never remove an instruction, a check or an account.
    # Include the memory floor last. The pricing inputs interact.
    costs = {}
    budget = ComputeBudget(True)
    for label, fields in (("control", ()), ("curve", ("curve25519_edwards_validate_point_cost",)),
                          ("hash", ("sha256_base_cost", "sha256_byte_cost")),
                          ("memory", ("mem_op_base_cost",))):
        for field in fields:
            setattr(budget, field, 0)
        with patch.object(pda, "LiteSVM", lambda: LiteSVM().with_compute_budget(budget)):
            costs[label] = replay()
    if costs["control"] != ordinary:
        raise ValueError("meter control differs from ordinary bank")
    def gap(label):
        return costs[label]["inline"] - costs[label]["reference"]
    parts = dict(curve=gap("control")-gap("curve"), hash=gap("curve")-gap("hash"),
                 memory_floor=gap("hash")-gap("memory"), residual=gap("memory"))
    if sum(parts.values()) != gap("control"):
        raise ValueError("meter accounting mismatch")
    return dict(commit=COMMIT, path=PATH, receipt=expected, meter=costs, parts=parts,
                images={k: dict(bytes=len(v), sha256=sha256(v).hexdigest()) for k, v in images.items()})


def main(elf_dir, inventory, out):
    data = json.loads(inventory.read_text(encoding="utf8"))
    peer = (elf_dir / (PATH+".so")).read_bytes()
    row, = [r for r in data["rows"] if r["path"] == PATH]
    if (data["commit"] != COMMIT or row["elf_sha256"] != sha256(peer).hexdigest()
            or row["elf_bytes"] != len(peer)):
        raise ValueError("unmatched PDA peer")
    report = measure(peer)
    costs = report["meter"]["control"]
    lines = ["### PDA creation at ordinary VM prices", "",
             "| Image | Bytes | CU |", "| --- | ---: | ---: |"]
    lines.extend(f"| {k} | {report['images'][k]['bytes']} | {cu} |" for k, cu in costs.items())
    lines.extend(["", "Sequential meter changes for the inline versus reference gap. "
                  "All checks still run. The memory minimum affects other operations too. "
                  "This diagnostic does not estimate a guaranteed minimum for an optimized implementation.", "",
                  "| Price removed | Change in gap (CU) |", "| --- | ---: |"])
    lines.extend(f"| {k} | {v} |" for k, v in report["parts"].items())
    (out / "pda-cost.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    (out / "pda-cost.md").write_text("\n".join(lines)+"\n", encoding="utf8")
    print(costs, report["parts"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("elf-dir", "inventory", "out"):
        parser.add_argument("--"+arg, required=True, type=Path)
    main(**vars(parser.parse_args()))
