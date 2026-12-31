"""Bind CLI images to independent promises, a pinned verifier and signed replays."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
PIN = "449fcdc73f5f0ccf3df4e62d7eb32b5d712f568a"
MAX = 2**64 - 1
# Fixed wire formats, independent of the compiler's ABI emitter. Each vector
# gives the argument, initial data, committed data and optional custom error.
CASES = {
    "counter": ("step", "count", "<Q", "set state.count = state.count", [
        (7, (20,), (27,), None),
        (1, (MAX-1,), (MAX,), None),
        (1, (MAX,), (MAX,), 11),
    ]),
    "clamp": ("value", "low high sample", "<QQQ", "set state.sample = value", [
        (1, (5, 8, 10), (5, 8, 5), None),
        (6, (5, 8, 10), (5, 8, 6), None),
        (MAX, (5, 8, 10), (5, 8, 8), None),
        (6, (8, 5, 10), (8, 5, 10), 6114),
    ]),
    "decision": ("revision", "version yes deny required status", "<QQQQB", "set state.status = 1", [
        (3, (3, 4, 2, 4, 0), (4, 4, 2, 4, 1), None),
        (3, (3, 4, 4, 4, 0), (4, 4, 4, 4, 2), None),
        (2, (3, 4, 2, 4, 0), (3, 4, 2, 4, 0), 7002),
        (MAX, (MAX, 4, 2, 4, 0), (MAX, 4, 2, 4, 0), 11),
    ]),
}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(data):
    return sha256(data).hexdigest()


def reference_proof():
    """Isolated child. Consume the candidate's IR, ELF and declarations as bytes."""
    require(sys.flags.isolated, "reference verifier requires python -I")
    path = Path(os.environ["PROMISE_REFERENCE"])
    require(path.is_absolute(), "PROMISE_REFERENCE must be an absolute worktree path")
    path = path.resolve(strict=True)
    require(path != ROOT, "expected a separate verifier worktree")

    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", path, *args],
                                       text=True, timeout=30).strip()

    require(Path(git("rev-parse", "--show-toplevel")).resolve() == path, "expected worktree root")
    require(git("rev-parse", "HEAD") == PIN, "incorrect verifier revision")
    require(not git("status", "--porcelain", "--untracked-files=all", "--ignored", "--", "rb"),
            "modified verifier or extra files in rb")
    sys.path.insert(0, str(path))
    import z3
    from rb import language
    from rb.checks import promises, promise_spec

    for module in (language, promises, promise_spec):
        require(Path(module.__file__).resolve().is_relative_to(path / "rb"), "mixed verifier imports")
    request = json.load(sys.stdin)
    image, blob = (bytes.fromhex(request[key]) for key in ("elf", "ir"))
    reports = {}
    for label, hex_data in request["contracts"].items():
        raw = bytes.fromhex(hex_data)
        _, layout, statements = promise_spec.parse(raw)
        program = language.Program(blob)
        sizes, views, tails, words = promise_spec.match_layout(program, layout)
        report = promises.establish(program, image, statements, metadata_sizes=sizes, read_views=views,
                                    tails=tails, word_views=words, partition_admission=True)
        report.update(elf_sha256=digest(image), ir_sha256=digest(blob), promise_sha256=digest(raw),
                      solver=z3.get_version_string())
        reports[label] = report
    print(json.dumps(reports))


def cli(*args, code=0):
    result = subprocess.run([sys.executable, "-B", ROOT / "rootbit.py", *args, "--profile", "experimental"],
                            cwd=ROOT, text=True, capture_output=True, timeout=120)
    require(result.returncode == code, f"{args}: {result.stdout}{result.stderr}")
    return result.stdout


def replay(image, fmt, argument, initial, expected, error=None):
    from test_compact_families import execute

    data, before = pack("<Q", argument), pack(fmt, *initial)
    (failure, after, fee, transaction), units = execute(image, data, before)
    require(after == pack(fmt, *expected), f"unexpected account bytes {after.hex()}")
    require((failure is None if error is None else f"Custom({error})" in (failure or "")),
            f"expected error {error}, observed {failure}")
    require(fee > 0 and units > 0, "missing VM costs")
    return dict(elf_sha256=digest(image), transaction_sha256=digest(transaction), input_hex=data.hex(),
                before_hex=before.hex(), after_hex=after.hex(), error=failure, fee=fee, compute_units=units)


def verify(name, directory):
    arg, fields, fmt, false_effect, vectors = CASES[name]
    original = ROOT / "scale/promises" / (name + ".promise")
    contract = directory / "promises" / original.name
    contract.parent.mkdir(parents=True)
    contract.write_bytes(original.read_bytes())
    relative = original.read_text().splitlines()[0].removeprefix("source ")
    src = (original.parent / relative).resolve(strict=True)
    require(src.is_relative_to(ROOT / "scale") and src.suffix == ".root", "unexpected fixture path")
    source = (contract.parent / relative).resolve()
    require(source.is_relative_to(directory), "source outside fixture directory")
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(src.read_bytes())
    paths = {ext: directory / f"{name}.{ext}" for ext in ("so", "rbb", "json")}
    for ext, path in paths.items():
        cli(source, "--emit", ext, "-o", path)
    image, blob = paths["so"].read_bytes(), paths["rbb"].read_bytes()
    manifest = json.loads(paths["json"].read_text())["build_manifest"]
    require(manifest["policy"] == "checked" and manifest["profile"] == "experimental", manifest)
    require(manifest["elf_sha256"] == digest(image) and manifest["ir_sha256"] == digest(blob), manifest)

    changed = directory / "changed.so"
    changed.write_bytes(image[:-1] + bytes([image[-1] ^ 1]))
    mismatch = json.loads(cli("certify", contract, "--against", changed, code=1))
    require(mismatch == dict(status="inconclusive", reason="ELF differs from candidate build"), mismatch)
    mismatch["elf_sha256"] = digest(changed.read_bytes())

    wrong = contract.with_name("wrong.promise")
    lines = contract.read_text().splitlines()
    lines[next(i for i, line in enumerate(lines) if line.startswith("set "))] = false_effect
    wrong.write_text("\n".join(lines) + "\n")
    contracts = {"original": contract, "wrong_effect": wrong}
    request = dict(elf=image.hex(), ir=blob.hex(), contracts={k: v.read_bytes().hex() for k, v in contracts.items()})
    reference = json.loads(subprocess.check_output(
        [sys.executable, "-I", "-B", Path(__file__).resolve(), "--reference-proof"],
        input=json.dumps(request), text=True, timeout=180))
    proofs, witnesses = {}, {}
    for key, path in contracts.items():
        valid = key == "original"
        current = json.loads(cli("certify", path, "--against", paths["so"], code=0 if valid else 1))
        pinned = reference[key]
        require(current["build_manifest"] == manifest and current["source_sha256"] == digest(src.read_bytes()),
                "candidate build or source mismatch")
        require(pinned["ir_sha256"] == digest(blob) and pinned["input_partitions"]["coverage"] == "proved",
                "reference ABI or coverage mismatch")
        proofs[key] = dict(candidate=current, reference=pinned)
        status = "proved" if valid else "refuted"
        for verifier, report in proofs[key].items():
            require(report["elf_sha256"] == digest(image) and report["promise_sha256"] == digest(path.read_bytes()),
                    "wrong ELF or promise")
            require(report["status"] == status and report["claims"] == dict(OnlyIf="proved", Works="proved", Effect=status),
                    report)
            if not valid:
                case = report["counterexamples"]["Effect"]
                require(case["exit"] == 0 and case["actual"] != case["expected"], case)
                initial = case["initial"]
                keys = ["state." + field for field in fields.split()]
                witnesses[verifier] = replay(image, fmt, initial[arg], [initial[k] for k in keys],
                                             [case["actual"][k] for k in keys])
    return dict(name=name, source=str(src.relative_to(ROOT)), build_manifest=manifest, proofs=proofs,
                wrong_image=mismatch, replays=[replay(image, fmt, *v) for v in vectors],
                counterexample_replays=witnesses)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        examples = [verify(name, Path(temp).resolve() / name) for name in CASES]
    report = dict(reference_commit=PIN, examples=examples,
                  scope="Standalone fixed-account checked promises. Signed VM replays are finite observations.")
    with args.out.open("x", encoding="utf8") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    for example in examples:
        print(example["name"], example["build_manifest"]["elf_sha256"], "proved by both verifiers",
              len(example["replays"]), "vectors and 2 counterexamples replayed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--reference-proof"]:
        reference_proof()
    else:
        main()
