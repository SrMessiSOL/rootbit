"""Source-only, checked multi-handler builds shared by CLI and stdio MCP."""
import argparse
import json
from pathlib import Path

from . import __version__, client
from .build_profile import NAME, DISPATCH, digest
from .dispatch import bundle


def build(routes, profile):
    if profile != NAME:
        raise ValueError("unknown compilation profile")
    if not isinstance(routes, list) or not 1 <= len(routes) <= 256:
        raise ValueError("expected 1 to 256 inline handlers")
    sources = {}
    for row in routes:
        if not isinstance(row, dict) or row.keys() != {"tag", "source"}:
            raise ValueError("expected tag and source")
        tag, source = row["tag"], row["source"]
        if type(tag) is not int or not 0 <= tag <= 255 or tag in sources:
            raise ValueError("duplicate or invalid selector")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("expected nonempty inline source")
        sources[tag] = source

    ordered = sorted(sources.items())
    interfaces, layout = {}, []
    image = bundle(ordered, **DISPATCH, _interfaces=interfaces, _layout=layout)
    bindings, handlers = [], []
    for tag, source in ordered:
        blob, original = interfaces[source]
        abi = dict(original, linkedSelector=tag)
        ts = client.typed(abi)
        idl = (json.dumps(abi, indent=2) + "\n").encode()
        handlers.append(dict(tag=tag, source_sha256=digest(source.encode()), ir_sha256=digest(blob),
                             abi_sha256=digest(idl), typescript_sha256=digest(ts.encode())))
        bindings.append(dict(tag=tag, abi=abi, typescript=ts))
    manifest = dict(profile=NAME, version=__version__, policy="checked-dispatch", options=dict(DISPATCH),
                    elf_bytes=len(image), elf_sha256=digest(image), handlers=handlers,
                    sections=[dict(name=name, start_pc=start, end_pc=end) for name, start, end in layout])
    return image, dict(ok=True, build_manifest=manifest, bindings=bindings)


def run(argv):
    parser = argparse.ArgumentParser(prog="rootbit bundle", description=__doc__)
    parser.add_argument("routes", nargs="+", metavar="TAG=FILE.root")
    parser.add_argument("--profile", required=True, choices=[NAME])
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("-o", "--out", type=Path, help="create a new directory for the ELF, manifest and clients")
    target.add_argument("--against", type=Path, help="compare linked bytes with an existing ELF")
    args = parser.parse_args(argv)
    try:
        rows = []
        for arg in args.routes:
            tag, sep, path = arg.partition("=")
            if not sep or not tag.isdecimal() or not path.endswith(".root"):
                raise ValueError("expected TAG=FILE.root")
            rows.append(dict(tag=int(tag), source=Path(path).read_bytes().decode("utf-8")))
        image, result = build(rows, args.profile)
        manifest = json.dumps(result["build_manifest"], indent=2) + "\n"
        if args.against:
            if image != args.against.read_bytes():
                raise ValueError("ELF differs from linked experimental build")
            print(manifest, end="")
            return
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "program.so").write_bytes(image)
        for row in result["bindings"]:
            tag = str(row["tag"])
            (args.out / (tag + ".idl")).write_bytes((json.dumps(row["abi"], indent=2) + "\n").encode())
            (args.out / (tag + ".ts")).write_bytes(row["typescript"].encode())
        (args.out / "manifest.json").write_bytes(manifest.encode())
    except (OSError, ValueError, SyntaxError, ArithmeticError) as exc:
        parser.error(str(exc))
