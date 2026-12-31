"""Exercise the downloaded wheel outside the checkout, including the documented commands."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
from tempfile import TemporaryDirectory
import venv


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exercise(bundle, output, parent, offline):
    target = parent / ("core only" if offline else "with solver")
    venv.EnvBuilder(with_pip=True).create(target)
    binary = target / ("Scripts" if os.name == "nt" else "bin")
    exe = binary / ("python.exe" if os.name == "nt" else "python")
    cli = binary / ("rootbit.exe" if os.name == "nt" else "rootbit")
    env = os.environ.copy()
    for key in ["PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"]:
        env.pop(key, None)
    env.update(PYTHONNOUSERSITE="1", PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
               PIP_NO_CACHE_DIR="1", PATH=str(binary) + os.pathsep + env["PATH"])
    demo = target.parent / ("offline-demo" if offline else "demo")

    def run(*args, cwd=demo, success=True):
        p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")
        if (p.returncode == 0) != success or "Traceback" in p.stderr:
            raise ValueError(f"unexpected exit {p.returncode} from {args}\n{p.stdout}\n{p.stderr}")
        return p.stdout

    options = ["--no-index", "--require-hashes", "-r", "offline.txt"] if offline else [
        "--only-binary=:all:", "--require-hashes", "-r", "requirements.txt"]
    run(exe, "-m", "pip", "install", *options, cwd=bundle)
    run(exe, "-m", "pip", "check", cwd=bundle)
    info = json.loads(run(cli, "doctor", "--json", cwd=bundle))
    require(Path(info["module"]).resolve().is_relative_to(target.resolve()), "source checkout leaked into CLI")
    require(info["preview_commit"] == os.environ["GITHUB_SHA"], "wrong preview wheel")
    require((info["solver"] is None) if offline else info["solver"] == "4.13.4", "unexpected Z3 version")
    print(run(cli, "doctor", cwd=bundle))
    for name, expected in json.loads((bundle / "preview.json").read_bytes())["projects"].items():
        project = parent / (target.name + "-" + name)
        shutil.copytree(bundle / name, project)
        run(cli, "bundle", cwd=project)
        print(run(cli, "bundle", "--check", cwd=project))
        files = {p.name: digest(p) for p in (project / "build").iterdir()}
        require(files == expected, f"{name} linked program or client differs")
        print(f"{name} matched {len(files)} files including ELF {files['program.so']}")
    run(cli, "template", "counter", demo.name, cwd=parent)
    summary = run(cli, "test")
    print(summary)
    require("state.value 41 -> 42" in summary and "4 cases passed" in summary, "counter output mismatch")
    rows = [json.loads(row) for row in run(cli, "test", "src/main.root", "tests/cases.json",
                                         "--profile", "experimental").splitlines()]
    require([row["status"] for row in rows] == [0, 13, 3, 11], "first errors changed")
    require([row["state"]["state.value"] for row in rows] == [42, 41, 41, 2**64-1], "state mismatch")
    print(run(cli, "build", "--profile", "experimental"))
    image = demo / "build/main.so"
    require(image.read_bytes()[:4] == b"\x7fELF", "invalid image")
    sha = digest(image)
    run(cli, "build", "--profile", "experimental", "--emit", "json")
    manifest = json.loads((demo / "build/main.json").read_text())["build_manifest"]
    require(manifest["profile"] == "experimental" and manifest["elf_sha256"] == sha, "profile drift")
    cmd = [cli, "certify", "counter.promise", "--profile", "experimental", "--against", "build/main.so"]
    if offline:
        missing = json.loads(run(*cmd, success=False))
        require(missing["status"] == "inconclusive" and "z3" in missing["reason"].lower(),
                "missing solver was not reported")
        return sha
    report = json.loads(run(*cmd))
    require(report["status"] == "proved" and report["claims"] == dict.fromkeys(
        ("OnlyIf", "Works", "Effect"), "proved"), "missing counter claim")
    require(report["elf_sha256"] == sha and report["build_manifest"] == manifest, "different certified image")
    print(f"Certified {image.stat().st_size} bytes {sha} {report['claims']}")
    output.mkdir(parents=True, exist_ok=True)
    (output / "main.so").write_bytes(image.read_bytes())
    (output / "counter.promise").write_bytes((demo / "counter.promise").read_bytes())
    (output / "certificate.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (output / "tests.txt").write_text(summary, encoding="utf-8")
    run(cli, "build", "--profile", "experimental", "--emit", "idl")
    require(json.loads((demo / "build/main.idl").read_bytes())["program"] == "counter",
            "wrong generated interface")
    cases = demo / "tests/cases.json"
    data = json.loads(cases.read_bytes())
    data[0]["inputs"]["amount"] = 2
    cases.write_text(json.dumps(data), encoding="utf-8")
    mismatch = subprocess.run([cli, "test"], cwd=demo, env=env, capture_output=True, text=True)
    require(mismatch.returncode and "expected 42, got 43" in mismatch.stderr,
            "the incorrect expectation in the walkthrough did not fail as described")
    data[0]["expect"]["state.value"] = 43
    cases.write_text(json.dumps(data), encoding="utf-8")
    require("state.value 41 -> 43" in run(cli, "test"), "edited example did not pass")
    altered = bytearray(image.read_bytes())
    altered[-1] ^= 1
    image.write_bytes(altered)
    changed = json.loads(run(*cmd, success=False))
    require(changed["status"] == "inconclusive" and "ELF differs" in changed["reason"],
            "different image was accepted")
    return sha


def main(bundle, output):
    meta = json.loads((bundle / "preview.json").read_bytes())
    require(meta["revision"] == os.environ["GITHUB_SHA"], "wrong preview artifact")
    require(digest(bundle / meta["wheel"]) == meta["wheel_sha256"], "wheel digest mismatch")
    checkfiles = set()
    for row in (bundle / "SHA256SUMS").read_text().splitlines():
        wanted, name = row.split("  ", 1)
        path = bundle / name
        require(name not in checkfiles and path.resolve().is_relative_to(bundle.resolve())
                and path.is_file() and digest(path) == wanted, f"changed artifact {name}")
        checkfiles.add(name)
    require(checkfiles == {p.relative_to(bundle).as_posix() for p in bundle.rglob("*")
                           if p.is_file()} - {"SHA256SUMS"}, "incomplete preview inventory")
    with TemporaryDirectory(prefix="rootbit preview ") as folder:
        parent = Path(folder)
        offline = exercise(bundle, output, parent, True)
        verified = exercise(bundle, output, parent, False)
        require(offline == verified, "core and verification installs emitted different bytes")
    print("The offline and solver installations produced the same ELF. Altered ELF rejected.")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
