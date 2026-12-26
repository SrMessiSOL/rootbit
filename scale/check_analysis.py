"""Report actual frontend coverage. All files count, including fallback cases."""

from collections import Counter
from pathlib import Path
import sys

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parent))
from rb import ir, project
from rb.compiler import compile_program

counts = Counter()
for p in sorted(root.glob("*.root")):
    src = project.source(p)
    for name in ("pool_state.inc", "pool_guards.inc"):
        src = src.replace("# include " + name, (root / name).read_text().rstrip())
    blob, model = ir.encode_typed(src)
    compile_program(blob)
    mode = "legacy" if model is None else "typed" if model.analysis.entry else "mixed"
    counts[mode] += 1
    print(p.name, mode, model.analysis.fallback if model else ())
print(dict(counts))
