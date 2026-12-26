from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb.dispatch import bundle

for name, handlers in {
    "rate-limit": ["init_rate", "withdraw"],
    "timelock": ["init_timelock", "propose", "execute", "cancel", "propose"],
}.items():
    code = bundle(
        [
            (tag, Path(__file__).with_name(src + ".root").read_text())
            for tag, src in enumerate(handlers)
        ]
    )
    (Path(sys.argv[1]) / (name + "-rootbit-original.so")).write_bytes(code)
    print(name, len(code))
