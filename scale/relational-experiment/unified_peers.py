"""Check the actual integrated images against the direct ABI contracts and peers."""
import gzip
import json
from pathlib import Path
import sys

import z3
import linked_check as linked
import replay
from scale.matrix import unified
from scale.matrix.checked_trials import PROFILES


def main(folder):
    if not __debug__:
        raise ValueError("run with assertions enabled")
    fixed = folder / "fixed-layout"
    prior = json.loads(gzip.decompress((fixed / "comparison_receipts.json.gz").read_bytes()))
    results = {}
    for name, contract in linked.contracts().items():
        assert json.loads((linked.ROOT / f"{name}.contract.json").read_bytes()) == contract
        source = (linked.ROOT / "sources" / (name + ".root")).read_bytes()
        images, identity = unified.build(source, name, profiles=(unified.TRIAL, PROFILES["together"]))
        (control_image, candidate), expanded = unified.build(
            source, name, profiles=(PROFILES["together"],
                                    dict(PROFILES["together"], extended_bounds=True, fused_borrow=True)))
        assert control_image == images[-1]
        vectors = replay.gen(name)
        assert vectors == prior[name]["cases"] and len(vectors) == unified.word_small.PINS[name][0]
        control = prior[name]["receipts"]["rootbit-proof"]
        results[name] = {}
        for profile, image in zip(("integrated", "together", "extended"), [*images, candidate], strict=True):
            view = linked.canonical_code_view(image)
            queries = []
            proof = linked.verify(view, contract, merged=True, timeout_ms=30000, queries=queries)
            assert proof["status"] == "proved_in_model" and queries, (name, profile, proof)
            for q in queries:
                solver = z3.Solver()
                solver.set(timeout=30000)
                solver.from_string(q["smt2"])
                assert solver.check() == z3.unsat
            rows = replay.replay(name, image, vectors, profile)
            for old, new in zip(control, rows, strict=True):
                assert new["match"] and old == dict(new, cu=old["cu"]) and new["cu"] <= old["cu"]
            ok = replay.stats([r["cu"] for r in rows if not r["failed"]])
            reject = replay.stats([r["cu"] for r in rows if r["failed"]])
            print(name, profile, len(image), "bytes", ok["mean"], "CU per success,",
                  reject["mean"], "CU per rejection,", len(queries), "linked queries")
            (folder / f"{name}-{profile}.so").write_bytes(image)
            ir_hash = expanded["candidate_ir_sha256"] if profile == "extended" else identity["ir_sha256"]
            results[name][profile] = dict(ir_sha256=ir_hash, source_sha256=linked.sha(source),
                                          elf_sha256=linked.sha(image), proof=proof, queries=queries,
                                          accepted=ok, rejected=reject, receipts=rows)
            control = rows
    with gzip.open(folder / "unified-peers.json.gz", "wt", encoding="utf8") as out:
        json.dump(results, out, indent=2)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
