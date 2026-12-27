"""Reproducible compiler bundle for the static GitHub Pages worker."""
import argparse
import ast
from importlib.util import resolve_name
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_STORED


def entry(name):
    """Keep the Unix ZIP creator tag used by the Linux distribution on all hosts."""
    info = ZipInfo(name)
    info.create_system = 3
    return info


def dependencies(path):
    """Include imports inside functions and branches without executing the compiler."""
    for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("rb."):
                    yield alias.name[3:]
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), "rb")
            if module == "rb":
                for alias in node.names:
                    if alias.name != "__version__":  # Defined by rb/__init__.py.
                        yield alias.name
            elif module.startswith("rb."):
                yield module[3:]


def compiler_modules(root):
    # The Python entry points in docs/compiler.js. Only ship their dependency tree.
    pending = {"__init__", "compiler", "language", "ir", "client", "profile", "dev", "fixture"}
    seen = set()
    while pending:
        name = pending.pop()
        seen.add(name)
        pending.update(set(dependencies(root / "rb" / (name + ".py"))) - seen)
    return sorted(seen)


root=Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, default=root/'docs/compiler.zip')
output = parser.parse_args().output
modules = compiler_modules(root)
with ZipFile(output,'w') as bundle:
    for name in modules:
        path=f'rb/{name}.py'
        bundle.writestr(entry(path),(root/path).read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry('finance.root'),(root/'compare/full.root').read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("portfolio.root"),(root/"examples/v24/portfolio.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("portfolio.json"),json.dumps(json.loads((root/"examples/v24/portfolio.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
    bundle.writestr(entry("orders.root"),(root/"examples/v27/orders.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("orders.json"),json.dumps(json.loads((root/"examples/v27/orders.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
    bundle.writestr(entry("fees.root"),(root/"examples/v25/fees.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("fees.json"),json.dumps(json.loads((root/"examples/v25/fees.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
    case=json.loads((root/'sdk/rent.json').read_text())[0]
    case.pop('expect',None)
    bundle.writestr(entry('case.json'),json.dumps(case,indent=2),compress_type=ZIP_STORED)
    bundle.writestr(entry("quotes.root"),(root/"examples/v34/quotes.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("quotes.json"),json.dumps(json.loads((root/"examples/v34/quotes.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
