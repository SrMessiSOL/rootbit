"""Assemble the guided ZIP from the installed wheel, original handlers and tested app."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def copy(src, dest):
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(ROOT / src, dest)


def linked(out, name, app):
    """Pin package expectations to an explicit checkout build independent of the project map."""
    folder = ROOT / "examples/custody" / name
    project = out / name
    copy(folder / "Rootbit.bundle.json", project / "Rootbit.bundle.json")
    routes = []
    for path in sorted(folder.glob("*.root")):
        copy(path, project / path.name)
        routes.append(f"{int(path.stem.split('_')[0])}={path}")
    with TemporaryDirectory() as work:
        installed, original = Path(work) / "installed", Path(work) / "checkout"
        subprocess.run([sys.executable, "-B", "rootbit.py", "bundle", "--profile", "experimental",
                        *routes, "-o", original], cwd=ROOT, check=True)
        subprocess.run([os.environ["ROOTBIT_PREVIEW_CLI"], "bundle", "-o", installed],
                       cwd=project, check=True)
        hashes = {p.name: digest(p) for p in installed.iterdir()}
        explicit = {p.name: digest(p) for p in original.iterdir()}
        if {k: v for k, v in hashes.items() if k != "index.ts"} != explicit or "index.ts" not in hashes:
            raise ValueError(f"{name} project differs from explicit checkout routes")
        if name == "escrow":
            for filename, expected in explicit.items():
                if digest(app / "generated" / filename) != expected:
                    raise ValueError(f"browser used another {filename}")
        return hashes


def main(out, app):
    manifest = json.loads((out / "preview.json").read_bytes())
    if manifest["revision"] != os.environ["GITHUB_SHA"]:
        raise ValueError("another preview revision")
    manifest["projects"] = {name: linked(out, name, app) for name in ("vault", "escrow", "vesting")}
    client = out / "vault/client"
    copy("sdk/index.ts", client / "sdk.ts")
    for name in ("accounts.ts", "adapter.ts", "package-lock.json"):
        copy("sdk/kit/" + name, client / name)
    for name in ("vault.ts", "demo.ts", "README.md"):
        copy("sdk/kit/preview/" + name, client / name)
    package = json.loads((ROOT / "sdk/kit/package.json").read_bytes())
    package["scripts"] = {"check": "tsc --strict --noEmit --target ES2023 --module NodeNext "
                          "--allowImportingTsExtensions --types node demo.ts",
                          "demo": "node demo.ts"}
    (client / "package.json").write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
    for path in ("tools/preview/vault_replay.py", "tools/custody/replay.py",
                 "tools/custody/kit.py"):
        copy(path, out / path)
    # Keep the compiler matrix's frozen Linux-only reference unchanged.
    copy("tools/preview/litesvm.lock", out / "tools/security/litesvm.lock")
    vsix, = (ROOT / "dist").glob("rootbit-*.vsix")
    with ZipFile(vsix) as archive:
        for path in ("extension.js", "package.json", "rootbit.tmLanguage.json", "README.md"):
            if archive.read("extension/" + path) != (ROOT / "editor" / path).read_bytes():
                raise ValueError(f"extension file differs: {path}")
    copy(vsix, out / vsix.name)
    copy("editor/README.md", out / "EDITOR.md")
    copy(app / "Rootbit-Escrow.html", out / "Rootbit-Escrow.html")
    for filename in ("manrope-LICENSE.txt", "ibm-plex-sans-LICENSE.txt"):
        copy("docs/" + filename, out / "licenses" / filename)
    copy("docs/manrope.woff2", out / "door/web/manrope.woff2")
    copy("tools/preview/start.py", out / "start.py")
    copy("examples/custody/vault/tests/litesvm.json", out / "vault/tests/litesvm.json")
    copy("docs/LITESVM.md", out / "LITESVM.md")
    copy("sdk/borsh.ts", out / "sdk/borsh.ts")
    copy("interop/anchor_port/BORSH.md", out / "interop/anchor_port/BORSH.md")
    for pattern in ("*.root", "Rootbit.bundle.json", "README.md", "replay.py", "tests/litesvm.json"):
        for example in ("airdrop", "guestbook"):
            folder = ROOT / "examples" / example
            for path in folder.glob(pattern):
                copy(path, out / example / path.relative_to(folder))
    source = ROOT / "apps/door"
    tracked = subprocess.check_output(["git", "ls-files", "-z", "apps/door"], cwd=ROOT)
    for raw in tracked.split(b"\0"):
        if raw:
            path = ROOT / raw.decode()
            copy(path, out / "door" / path.relative_to(source))
    manifest.update(escrow_html_sha256=digest(out / "Rootbit-Escrow.html"), editor=vsix.name,
                    channel="developer-preview", example="door")
    (out / "preview.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    inventory = "".join(f"{digest(p)}  {p.relative_to(out).as_posix()}\n"
                        for p in sorted(out.rglob("*")) if p.is_file())
    with (out / "SHA256SUMS").open("x", encoding="utf-8") as stream:
        stream.write(inventory)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(f"\nSHA256SUMS digest `{digest(out / 'SHA256SUMS')}`\n", file=summary)
        for name, files in manifest["projects"].items():
            print(f"- {name} ELF `{files['program.so']}`", file=summary)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
