"""Use only the packaged compiler and stdlib to check the playground's Python entry."""
from pathlib import Path
import sys
from zipfile import ZipFile

archive = Path(__file__).resolve().parents[1] / "docs/compiler.zip"
sys.path.insert(0, str(archive))

from rb.compiler import Compiler
from rb.language import Program
from rb.ir import encode
from rb.client import interface, typed
from rb.profile import analyze
from rb.dev import simulate
from rb.fixture import pack, writable_state

if not str(Path(sys.modules["rb"].__file__)).startswith(str(archive)):
    raise RuntimeError("unexpected compiler location")
with ZipFile(archive) as bundle:
    for item in ("finance.root", "portfolio.root", "orders.root", "fees.root", "quotes.root"):
        metadata = {}
        compiler = Compiler(Program(encode(bundle.read(item).decode(), metadata)))
        binary, _ = compiler.build()
        if not binary.startswith(b"\x7fELF") or not typed(interface(compiler.p, metadata)) or not analyze(compiler):
            raise RuntimeError(item)
        print(item, len(binary))

# Compile the documented runtime-region example with the distributed modules.
spec = (archive.parents[1] / "scale/DYNAMIC_TAIL.md").read_text(encoding="utf-8")
example = spec.split("~~~text\n", 1)[1].split("~~~", 1)[0]
binary, _ = Compiler(Program(encode(example))).build()
if not binary.startswith(b"\x7fELF"):
    raise RuntimeError("dynamic record view")
print("dynamic record view", len(binary))
