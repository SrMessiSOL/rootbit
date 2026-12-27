import sys, tomllib, hashlib, subprocess as sp, concurrent.futures as cf, tarfile
from pathlib import Path

dest = Path(sys.argv[2]) / "vendor"
dest.mkdir(parents=True, exist_ok=True)


def vendor(pkg):
    n, v = pkg["name"], pkg["version"]
    path = dest / f"{n}-{v}.crate"
    sp.run(
        [
            "curl",
            "-fsSL",
            "--max-time",
            "35",
            f"https://static.crates.io/crates/{n}/{n}-{v}.crate",
            "-o",
            path,
        ],
        check=True,
    )
    if hashlib.sha256(path.read_bytes()).hexdigest() != pkg["checksum"]:
        raise ValueError(path)
    with tarfile.open(path) as f:
        f.extractall(dest, filter="data")


with cf.ThreadPoolExecutor(5) as ex:
    list(
        ex.map(
            vendor,
            [
                p
                for p in tomllib.load(open(Path(sys.argv[1]) / "Cargo.lock", "rb"))["package"]
                if p["name"]
                in (
                    "pinocchio",
                    "pinocchio-token",
                    "pinocchio-associated-token-account",
                    "pinocchio-system",
                    "solana-instruction-view",
                    "solana-account-view",
                )
            ],
        )
    )
