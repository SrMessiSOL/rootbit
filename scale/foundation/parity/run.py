"""Compare identical inputs under a fixed policy, never mixing diagnostics into costs."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from .. import rates, token_config, extra
from .controls import base_cases, guard_cases

ROOT = Path(__file__).resolve().parents[3]


def digest(data):
    return sha256(data).hexdigest()


def identity(expected):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    if (git("rev-parse", "HEAD") != expected or git("status", "--porcelain")
            or Path.cwd().resolve() != ROOT):
        raise ValueError("expected a clean checkout at the requested commit")
    for name, mod in list(sys.modules.items()):
        if name.startswith(("rb.", "scale.foundation.")) and getattr(mod, "__file__", None):
            if not Path(mod.__file__).resolve().is_relative_to(ROOT):
                raise ValueError("mixed checkouts: " + name)
    return dict(revision=expected, compiler_tree=git("rev-parse", "HEAD:rb"),
                python=sys.version.split()[0], solders=version("solders"))


def compile_image(kind, **options):
    module, key = (token_config, "unblock") if kind == "unblock" else (rates, "core")
    compiler = module.bundle
    with patch.object(module, "bundle", wraps=compiler) as link:
        ordinary = module.build(key)
        link.assert_called_once()
    routes, = link.call_args.args
    flags = {**link.call_args.kwargs, **options}
    image = compiler(routes, **flags)
    if not options and ordinary != image:
        raise ValueError("unstable ordinary build")
    return image, dict(options=flags, sources=[dict(tag=tag, sha256=digest(src.encode()))
                                              for tag, src in routes])


def verify_image(folder, entry):
    path = (folder / entry["path"]).resolve()
    if not path.is_relative_to(folder) or not entry["source_sha256"]:
        raise ValueError("missing source or external image")
    data = path.read_bytes()
    if len(data) != entry["elf_bytes"] or digest(data) != entry["elf_sha256"]:
        raise ValueError("Pinocchio ELF drift")
    return data


def measured(images, cases):
    rows = []
    for case in cases:
        tx = extra.signed(case)
        costs = {}
        if case.peer_error is not None or (case.error is not None and case.changes):
            raise ValueError(("unequal contract", case.name))
        for label, image in images.items():
            try:
                a, b = (extra.replay(image, case, tx, case.error) for _ in range(2))
            except ValueError as exc:
                raise ValueError((case.name, label, str(exc))) from exc
            if a != b:
                raise ValueError(("unstable compute", case.name, label))
            costs[label] = a
        rows.append(dict(name=case.name, tx_sha256=digest(bytes(tx)), cu=costs,
                         initial=extra.state_hash(case.accounts),
                         final=extra.state_hash(case.accounts | case.changes),
                         fee=5000*len(tx.signatures), error=case.error,
                         index=None if case.error is None else len(case.calls)-1,
                         trace=[[i, depth, str(pid), list(map(str, keys)), data.hex()]
                                for i, depth, pid, keys, data in case.expected_trace()]))
    return rows


def inventory(rows):
    # Keep program inputs and histories distinct even if the signed bytes repeat.
    keys = [(r["name"], r["tx_sha256"], r["initial"]) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("repeated comparison")
    return digest(json.dumps(keys, separators=(",", ":")).encode())


def summarize(rows):
    sums = {key: sum(r["cu"][key] for r in rows) for key in rows[0]["cu"]}
    result = dict(cases=len(rows), cu=sums, extra_checks=sums["matched"]-sums["original"])
    for label in ("rootbit", "compact", "inline"):
        diffs = [r["cu"][label]-r["cu"]["matched"] for r in rows]
        result[label] = dict(delta=sum(diffs), higher=sum(d > 0 for d in diffs),
                             lower=sum(d < 0 for d in diffs), tied=diffs.count(0), worst=max(diffs))
    return result


def compare(folder):
    manifest = (folder / "manifest.json").read_bytes()
    if digest(manifest) != "fbecf8c180a49c1b8da8462b7d6ea40ecda7d88c2564f68ab4655d2b9191c12b":
        raise ValueError("unexpected Pinocchio build manifest")
    catalog = json.loads(manifest)
    result = dict(manifest_sha256=digest(manifest), programs={})
    for kind in ("unblock", "rates"):
        info = {name: catalog["builds"][name][kind] for name in ("original", "matched")}
        images = {name: verify_image(folder, entry) for name, entry in info.items()}
        if info["original"]["source_sha256"] == info["matched"]["source_sha256"]:
            raise ValueError("expected independent builds before and after adding the checks")
        for label, opts in (("rootbit", {}), ("compact", dict(compact_scan=True)),
                            ("inline", dict(compact_scan=True, inline_bump=True))):
            image, meta = compile_image(kind, **opts)
            images[label] = image
            info[label] = dict(meta, elf_sha256=digest(image), elf_bytes=len(image))
        rows = measured(images, base_cases(kind))
        stricter = {k: v for k, v in images.items() if k != "original"}
        controls = measured(stricter, guard_cases(kind))
        ids = [inventory(rows), inventory(controls)]
        if ids != PINS[kind]:
            raise ValueError(("input drift", kind, ids))
        result["programs"][kind] = dict(images=info, cases=rows, controls=controls, inputs=ids,
                                        all=summarize(rows),
                                        success=summarize([r for r in rows if r["error"] is None]),
                                        rejection=summarize([r for r in rows if r["error"] is not None]))
    return result


PINS = {
    "unblock": ["42e258c0d4e00fab1c2ff9f7b206cdf3037b8bbd5443ef73d6934e56ec73d9b4",
                "37d091b00f187703484311ebec068a92ea8c0818a6c7356c35e341c4e8ae2382"],
    "rates": ["2aa8b113608b69df38f989850c8ec4368d93d5e373a6899d4aa48619f3e8e460",
              "87cdbd836ede6135ccff0fe9b2c5a9e8731dfa8ce4026ec06ff12ff2e84c5864"],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect", required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    before = identity(args.expect)
    report = compare(args.images.resolve())
    if identity(args.expect) != before:
        raise ValueError("checkout changed")
    args.out.write_bytes((json.dumps(dict(**before, **report), sort_keys=True, indent=2)+"\n").encode())
    for name, program in report["programs"].items():
        print(name, program["all"])


if __name__ == "__main__":
    main()
