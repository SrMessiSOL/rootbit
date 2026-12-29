"""Compare generated entry programs to a compiler-independent model."""

import argparse
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack
import subprocess
import sys

from scale.survey.entry_model import INITIAL, INPUTS, programs

ROOT = Path(__file__).resolve().parents[2]
PROFILES = {"default": {}, "checked": dict(typed_ranges=True, compact_math=True, register_alloc=True)}


def digest(data):
    return sha256(data).hexdigest()


def receipt(program, n, gate, actual):
    code, data = program.expected(n, gate)
    expected = None if code is None else (
        f"TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom({code}))))")
    error, after, fee, tx = actual
    # Two signers, no priority fee. Check the model even for identical profiles.
    if (error, after, fee) != (expected, data, 10000):
        raise AssertionError((program.label, program.name, n, gate, error, expected,
                              after.hex(), data.hex(), fee))
    return dict(tx_sha256=digest(tx), state_sha256=digest(after), fee=fee, custom=code)


def measure(corpus, execute):
    from rb import ir
    from rb.compiler import compile_program

    rows = []
    controls = {}
    totals = Counter()
    for program in corpus:
        source = program.source
        blob = ir.encode(source)
        profiles = {}
        for name, flags in PROFILES.items():
            image = compile_program(blob, **flags)[0]
            cases = []
            for n, gate in INPUTS:
                message = pack("<QB", n, gate)
                actual, cu = execute(image, message, INITIAL)
                result = receipt(program, n, gate, actual)
                # The first spelling is the neutral control. Compare the signed
                # bytes as well as all observable fields across names and modes.
                key = (program.label, n, gate)
                if controls.setdefault(key, actual) != actual:
                    raise AssertionError((key, program.name, name, "changed receipt"))
                if not isinstance(cu, int) or cu <= 0:
                    raise AssertionError((key, "invalid cost", cu))
                cases.append(dict(input_sha256=digest(message), cu=cu, **result))
                totals["commit" if result["custom"] is None else str(result["custom"])] += 1
            profiles[name] = dict(elf_sha256=digest(image), elf_bytes=len(image), cases=cases)
        rows.append(dict(label=program.label, name=program.name, source=source,
                         source_sha256=digest(source.encode()), ir_sha256=digest(blob),
                         profiles=profiles))
    return dict(totals=dict(totals), rows=rows)


def identity(expected):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    if (git("rev-parse", "HEAD") != expected or git("status", "--porcelain")
            or Path.cwd().resolve() != ROOT):
        raise ValueError("run from the clean checkout at the expected revision")
    for name, module in list(sys.modules.items()):
        if name == "rb" or name.startswith(("rb.", "scale.survey.", "tests.test_compact_families")):
            if not Path(module.__file__).resolve().is_relative_to(ROOT):
                raise ValueError(f"unexpected module location for {name}")
    return dict(revision=expected, compiler_tree=git("rev-parse", "HEAD:rb"),
                python=sys.version.split()[0], solders=version("solders"))


def check_inventory(report):
    # Guard against a generator or runner silently dropping the hard cases.
    rows = report["rows"]
    corpus = digest("".join(r["source"] for r in rows).encode())
    if (len(rows) != 174 or len({r["source_sha256"] for r in rows}) != 174
            or corpus != "1f4408ea03d620345ce413743331654a8a350d92e49ac0ada921c6bc54e99a02"):
        raise ValueError("changed entry corpus")
    messages = [pack("<QB", *values) for values in INPUTS]
    if digest(b"".join(messages)) != "7817f9579fdc57ec210f25d7aaa0278f9dfee7b525d180b0535100f41d29da1a":
        raise ValueError("changed input bytes or order")
    hashes = [digest(message) for message in messages]
    if any(set(row["profiles"]) != set(PROFILES)
           or any([case["input_sha256"] for case in profile["cases"]] != hashes
                  for profile in row["profiles"].values())
           for row in rows):
        raise ValueError("incomplete profile or input inventory")
    if report["totals"] != {"commit": 1192, "11": 1152, "711": 696, "712": 440}:
        raise ValueError("unexpected entry outcomes")


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--expect", required=True)
    args.add_argument("--out", required=True, type=Path)
    options = args.parse_args()
    if not __debug__:
        raise SystemExit("enable the VM harness assertions")
    before = identity(options.expect)
    from tests.test_compact_families import execute
    report = measure(programs(), execute)
    check_inventory(report)
    if identity(options.expect) != before:
        raise ValueError("compiler checkout changed during replay")
    payload = dict(**before, profiles=PROFILES, initial_sha256=digest(INITIAL),
                   inputs=INPUTS, **report)
    options.out.write_bytes((json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode())
    print(len(report["rows"]), "sources", report["totals"])


if __name__ == "__main__":
    main()
