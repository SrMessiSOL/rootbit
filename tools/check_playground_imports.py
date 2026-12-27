"""Use only the packaged compiler and stdlib to check the playground's Python entry."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--archive", type=Path, default=root / "docs/compiler.zip")
archive = parser.parse_args().archive.resolve()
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
spec = (root / "scale/DYNAMIC_TAIL.md").read_text(encoding="utf-8")
example = spec.split("~~~text\n", 1)[1].split("~~~", 1)[0]
binary, _ = Compiler(Program(encode(example))).build()
if not binary.startswith(b"\x7fELF"):
    raise RuntimeError("dynamic record view")
print("dynamic record view", len(binary))

# These programs use imports reached only at compile time. ABI 1 has no
# variable account list, so compare the ELF to the source compiler directly.
lookup = """program weather
checked integers
struct Sensor value:u64
account log mut owned device:pubkey reading:u64
account probes remaining lookup 4
lookup sample = probes[log.device] as Sensor else 63
    log.reading = sample.value
endlookup
accept
"""

owned = """program stock
checked integers
account lots remaining group 8 lot owned units:u64
for i in 0..len(lots)
    lot.units = lot.units + 1
done
accept
"""

for label, source, expected in (
    ("lookup", lookup, "c64f41f0f968147411b92bfcb5c4e3f620e5708091f22f30d192cbaf8c1fac2c"),
    ("owned group", owned, "71858505f9ce0d285ea32f8855755c1cba1c52d301d20787978717c38f5a8251"),
):
    compiler = Compiler(Program(encode(source)))
    compiler.record_bounds = compiler.typed_ranges = True
    binary, _ = compiler.build()
    digest = sha256(binary).hexdigest()
    if not binary.startswith(b"\x7fELF") or digest != expected:
        raise RuntimeError(f"{label} ELF mismatch: {digest}")
    print(label, len(binary), digest)
