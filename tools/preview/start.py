"""Start the Door tutorial from an extracted Developer Preview. No checkout required."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import venv

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exercise the bank and exit without a web server")
    parser.add_argument("--report", type=Path, help="write the check results to a new JSON file")
    parser.add_argument("--port", type=int, default=8787, help="local port for the demo")
    args = parser.parse_args()
    if args.report and (not args.check or args.report.exists()):
        parser.error("--report requires --check and an unused filename")
    if not (HERE / "preview.json").is_file():
        parser.error("Run start.py from the extracted Developer Preview ZIP.")
    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not node or not npm or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 24:
        parser.error("Install Node.js 24 with npm, reopen the terminal and try again.")
    if sys.version_info < (3, 10):
        parser.error("Use Python 3.13 with venv and pip.")
    meta = json.loads((HERE / "preview.json").read_bytes())
    with TemporaryDirectory(prefix="rb-door-") as folder:
        work = Path(folder)
        print("1/3  Installing the packaged compiler and LiteSVM in a temporary environment.", flush=True)
        target = work / "env"
        venv.EnvBuilder(with_pip=True).create(target)
        binary = target / ("Scripts" if os.name == "nt" else "bin")
        python = binary / ("python.exe" if os.name == "nt" else "python")
        cli = binary / ("rootbit.exe" if os.name == "nt" else "rootbit")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "NODE_PATH")}
        env.update(PATH=str(binary) + os.pathsep + env["PATH"], VIRTUAL_ENV=str(target),
                   PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
        def run(*command, cwd=work, capture=False):
            return subprocess.run(command, cwd=cwd, env=env, check=True,
                                  stdout=subprocess.PIPE if capture else None).stdout

        run(python, "-I", "-m", "pip", "install", "-q", "--only-binary=:all:", "--require-hashes",
            "-r", "offline.txt", "-r", "tools/security/litesvm.lock", cwd=HERE)
        info = json.loads(run(cli, "doctor", "--json", capture=True))
        if info["preview_commit"] != meta["revision"] or not Path(info["module"]).resolve().is_relative_to(target.resolve()):
            raise ValueError("Unexpected CLI revision or module path")
        print("2/3  Building Door and installing the pinned Kit client.", flush=True)
        app = work / "door"
        sdk = work / "vault/client"
        ignore = shutil.ignore_patterns("build", "node_modules", "__pycache__")
        shutil.copytree(HERE / "door", app, ignore=ignore)
        shutil.copytree(HERE / "vault/client", sdk, ignore=ignore)
        run(cli, "bundle", cwd=app)
        run(cli, "bundle", "--check", cwd=app)
        run(npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund", cwd=sdk)
        print("3/3  Running the local ticket bank. All keys are disposable.", flush=True)
        if args.check:
            report = args.report.resolve() if args.report else work / "report.json"
            run(python, "-I", "-B", "door.py", "check", report, cwd=app)
        else:
            print(f"Open http://127.0.0.1:{args.port}/ when the server is ready. Press Ctrl+C to stop.", flush=True)
            run(python, "-I", "-B", "door.py", "serve", "--port", str(args.port), cwd=app)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"Door could not start. {exc}")
