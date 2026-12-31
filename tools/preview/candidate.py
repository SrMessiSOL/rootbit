"""Seal the exact files that the fresh developer jobs will consume."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


def main(root, dest):
    revision = os.environ["GITHUB_SHA"]
    dest.mkdir()
    name = f"Rootbit-Developer-Preview-{revision[:12]}.zip"
    output = dest / name
    inventory = (root / "SHA256SUMS").read_bytes()
    files = sorted(p for p in root.rglob("*") if p.is_file())
    actual = bytearray()
    with ZipFile(output, "x") as archive:
        for path in files:
            entry = path.relative_to(root).as_posix()
            if path.is_symlink() or "\\" in entry or ":" in entry or "\n" in entry:
                raise ValueError(entry)
            data = path.read_bytes()
            if entry != "SHA256SUMS":
                actual.extend(f"{sha256(data).hexdigest()}  {entry}\n".encode())
            archive.writestr(ZipInfo(entry), data, compress_type=ZIP_DEFLATED, compresslevel=9)
    if actual != inventory:
        raise ValueError("Preview inventory changed before packaging")
    digest = sha256(output.read_bytes()).hexdigest()
    (dest / "SHA256SUMS").write_text(f"{digest}  {name}\n", encoding="ascii")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        print(f"filename={name}\ndigest={digest}", file=stream)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(f"\nCandidate \x60{name}\x60\n\nSHA-256 \x60{digest}\x60", file=summary)
    print(name, digest)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
