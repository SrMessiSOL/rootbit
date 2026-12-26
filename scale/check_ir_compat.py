"""Compare actual readers against the tagged source. Report debt without blessing it."""

import io
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "bb2e5df926331fbe92cfceb0b6a5cce1630a37fd"
DRIVER = """
from rb import ir
import sys
if sys.argv[1] == "compile":
    from rb.compiler import compile_program
    sys.stdout.buffer.write(compile_program(sys.stdin.buffer.read())[0])
elif sys.argv[1] == "encode":
    sys.stdout.buffer.write(ir.encode(sys.stdin.buffer.read().decode()))
else:
    try:
        ir.decode(sys.stdin.buffer.read())
    except ValueError as exc:
        print(str(exc))
        sys.exit(2)
    print("decoded")
"""


def run(root, mode, payload):
    return subprocess.run(
        [sys.executable, "-B", "-c", DRIVER, mode], cwd=root, input=payload, stdout=subprocess.PIPE
    )


def main():
    archive = subprocess.check_output(["git", "archive", "--format=zip", BASE, "rb"], cwd=ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            files.extractall(tmp)
        previous = Path(tmp) / "experimental"
        with zipfile.ZipFile(
            io.BytesIO(
                subprocess.check_output(
                    [
                        "git",
                        "archive",
                        "--format=zip",
                        "2d7ae2283319ba38953f6fbbf00c4bfb45a06ca5",
                        "rb",
                    ],
                    cwd=ROOT,
                )
            )
        ) as files:
            files.extractall(previous)
        failures = 0
        for name in (
            "control",
            "checked",
            "allocation",
            "reserve",
            "rates",
            "ledger_batch",
            "sensor_batch",
            "risk_window",
        ):
            control = name == "control"
            source = (
                b"program control\ninput n:u64\nrequire n != 0\naccept\n"
                if control
                else b"program simple\nchecked integers\ninput n:u64\nrequire n != 0\naccept\n"
                if name == "checked"
                else (ROOT / "scale" / (name + ".root")).read_bytes()
            )
            new = run(ROOT, "encode", source)
            new.check_returncode()
            run(ROOT, "decode", new.stdout).check_returncode()
            if control:
                old = run(tmp, "encode", source)
                old.check_returncode()
                run(ROOT, "decode", old.stdout).check_returncode()
                if old.stdout != new.stdout:
                    raise SystemExit("control encoding changed")
            reference = tmp if control else previous
            prior = run(reference, "encode", source)
            prior.check_returncode()
            before = run(reference, "compile", prior.stdout)
            after = run(ROOT, "compile", new.stdout)
            before.check_returncode()
            after.check_returncode()
            if before.stdout != after.stdout:
                raise SystemExit(f"{name} changed ELF")
            result = run(tmp, "decode", new.stdout)
            if result.returncode not in (0, 2) or control:
                result.check_returncode()
            print(name, new.stdout[:4].hex(), result.stdout.decode().strip())
            if not control and (new.stdout[:5] != b"RB\x07\x00\x01" or result.returncode != 2):
                raise SystemExit("extended encoding or tagged rejection changed")
            if result.returncode and new.stdout[:4] == old.stdout[:4]:
                failures += 1
        print("same-header rejections:", failures)
        if failures and "--strict" in sys.argv:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
