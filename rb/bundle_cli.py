"""Source-only, checked multi-handler builds shared by CLI and stdio MCP."""
import argparse
import json
from pathlib import Path
import re

from . import __version__, client, project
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


PROJECT = "Rootbit.bundle.json"


def _unique(fields):
    if len(dict(fields)) != len(fields):
        raise ValueError(f"duplicate JSON field in {PROJECT}")
    return dict(fields)


def load_project(root):
    """Read a data-only list of local handlers. Never run a project script."""
    path = project.local(root, PROJECT)
    if not path.is_file():
        raise ValueError(f"run in a directory containing {PROJECT} or supply TAG=FILE.root routes")
    spec = json.loads(project.read(path), object_pairs_hook=_unique)
    if (not isinstance(spec, dict) or spec.keys() != {"profile", "handlers"}
            or spec["profile"] != NAME or not isinstance(spec["handlers"], list)
            or not 1 <= len(spec["handlers"]) <= 256):
        raise ValueError(f"{PROJECT} requires profile {NAME} and 1 to 256 handlers")
    names, routes = {}, []
    for i, handler in enumerate(spec["handlers"]):
        if not isinstance(handler, dict) or handler.keys() != {"name", "tag", "source"}:
            raise ValueError(f"handler {i} requires name, tag and source")
        name, tag, src = handler["name"], handler["tag"], handler["source"]
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name)
                or name in names.values()):
            raise ValueError(f"duplicate or invalid handler name at index {i}")
        if type(tag) is not int or not 0 <= tag <= 255 or tag in names:
            raise ValueError(f"duplicate or invalid selector for {name}")
        if (not isinstance(src, str) or not re.fullmatch(r"(?:[\w-]+/)*[\w-]+\.root", src, re.ASCII)):
            raise ValueError(f"expected a local .root path for {name}")
        names[tag] = name
        routes.append(dict(tag=tag, source=project.source(project.local(root, src))))
    return routes, names


def instruction_index(bindings, names):
    """Preserve each generated client's types and supply its selector internally."""
    imports, methods = [], []
    for row in bindings:
        tag = row["tag"]
        fields = row["abi"]["inputs"]
        if not fields or fields[0]["type"] != "u8" or fields[0]["offset"] != 0:
            raise ValueError(f"{names[tag]} needs a leading u8 selector for the typed client")
        selector = json.dumps(fields[0]["name"])
        mod = f"route{tag}"
        imports.append(f"import * as {mod} from './{tag}.ts'")
        methods.extend([
            f'  {names[tag]}(programId: string, accounts: {mod}.Accounts, args: Omit<{mod}.Args, {selector}>) {{',
            f'    return {mod}.instruction(programId, accounts, {{ ...args, {selector}: {tag} }})',
            "  },",
        ])
    return "\n".join([*imports, "", "export const instructions = {", *methods, "} as const", ""]).encode()


def outputs(image, result, names):
    files = {"program.so": image,
             "manifest.json": (json.dumps(result["build_manifest"], indent=2) + "\n").encode()}
    for row in result["bindings"]:
        tag = str(row["tag"])
        files[tag + ".idl"] = (json.dumps(row["abi"], indent=2) + "\n").encode()
        files[tag + ".ts"] = row["typescript"].encode()
    if names:
        files["index.ts"] = instruction_index(result["bindings"], names)
    return files


def check_outputs(directory, files):
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError(f"expected a build directory at {directory}")
    if set(files) != {p.name for p in directory.iterdir()}:
        raise ValueError(f"unexpected or missing files in {directory}. Rebuild in a fresh directory with -o")
    for name, data in files.items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"{path} differs from the current sources. Rebuild in a fresh directory with -o")


def run(argv):
    parser = argparse.ArgumentParser(prog="rootbit bundle", description=__doc__)
    parser.add_argument("routes", nargs="*", metavar="TAG=FILE.root",
                        help=f"omit routes to use {PROJECT} and generate build/index.ts")
    parser.add_argument("--profile", choices=[NAME])
    target = parser.add_mutually_exclusive_group()
    target.add_argument("-o", "--out", type=Path, help="create a new directory for the ELF, manifest and clients")
    target.add_argument("--against", type=Path, help="compare linked bytes with an existing ELF")
    target.add_argument("--check", nargs="?", const=Path("build"), type=Path,
                        help="compare all generated files with an existing directory (default build)")
    args = parser.parse_args(argv)
    try:
        rows, names = [], {}
        if not args.routes:
            rows, names = load_project(Path.cwd())
        elif not args.profile or not (args.out or args.against or args.check):
            parser.error("explicit routes require --profile and one of -o, --against or --check")
        for arg in args.routes:
            tag, sep, path = arg.partition("=")
            if not sep or not tag.isdecimal() or not path.endswith(".root"):
                raise ValueError("expected TAG=FILE.root")
            rows.append(dict(tag=int(tag), source=Path(path).read_bytes().decode("utf-8")))
        image, result = build(rows, args.profile or NAME)
        if args.against:
            if image != args.against.read_bytes():
                raise ValueError("ELF differs from linked experimental build")
            print(json.dumps(result["build_manifest"], indent=2))
            return
        files = outputs(image, result, names)
        directory = args.out or args.check or Path("build")
        if args.check or (not args.out and directory.exists()):
            check_outputs(directory, files)
            print(f"Verified {len(files)} files in {directory} against profile {NAME}")
            return
        directory.mkdir(parents=True, exist_ok=False)
        for filename, data in files.items():
            with (directory / filename).open("xb") as dest:
                dest.write(data)
        if names:
            print(f"Built {directory}/program.so ({len(image)} bytes, profile {NAME})")
            print(f"Generated {directory}/index.ts with {', '.join(names[k] for k in sorted(names))}")
    except (OSError, ValueError, SyntaxError, ArithmeticError) as exc:
        parser.error(str(exc))
