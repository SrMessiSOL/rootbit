"""Compare emitted client bytes and metas against hand-written application fixtures."""
from pathlib import Path
import subprocess
import tempfile
import sys

from .actions import Action, Param, Role, Access
from .clients import emit
from .orders import actions


# key id, signer bit and writable bit are concatenated in this output format.
ORDERS = [
    ("reserve", ["shop", "order", "buyer"], "units", 3, "0a0300000000000000 101 201 310"),
    ("approve", ["shop", "order", "manager"], "units", 3, "0b0300000000000000 100 201 310"),
    ("cancel", ["shop", "order", "buyer"], "units", 3, "0c0300000000000000 101 201 310"),
    ("deliver", ["shop", "order", "manager"], "units", 3, "0d0300000000000000 100 201 310"),
    ("inspect", ["order"], "phase", 4, "0e04 100"),
]


def compare(folder, operations, cases, tsc):
    emit(folder, operations)
    js = """
function print(p) {
  console.log(Buffer.from(p.data).toString("hex"), ...p.keys.map(
    m => m.pubkey + Number(m.isSigner) + Number(m.isWritable)));
}
"""
    direct, typed = [], []
    rust = ['include!("client.rs");', 'fn report(p: Plan) {',
            'for b in p.data { print!("{:02x}", b); }',
            'for m in p.keys { print!(" {}{}{}", m.key[0], m.signer as u8, m.writable as u8); }',
            'println!(); }', 'fn main() {']
    for name, keys, param, val, _ in cases:
        accounts = ", ".join(f"{k}: '{i}'" for i, k in enumerate(keys, 1))
        args = f"{{{accounts}}}, {{{param}: {val}n}}"
        direct.append(f"print(plan('{name}', {args}));")
        typed.append(f"print(ix_{name}({args}));")
        key_args = ", ".join(f"[{i};32]" for i in range(1, len(keys)+1))
        rust.append(f"report(ix_{name}({key_args}, {val}).unwrap());")
    expected = [r[-1] for r in cases]

    def check(cmd):
        rows = subprocess.check_output(cmd, cwd=folder, text=True).splitlines()
        if rows != expected:
            raise ValueError((cmd, expected, rows))

    (folder / "probe.mjs").write_text('import {plan} from "./client.mjs";\n' + js + "\n".join(direct))
    check(["node", "probe.mjs"])
    if tsc:
        subprocess.run(["node", str(Path(tsc).resolve()), "--strict", "--target", "es2022",
                        "--module", "nodenext", "typed.mts"], cwd=folder, check=True)
        imports = ", ".join("ix_" + n for n in dict.fromkeys(r[0] for r in cases))
        (folder / "probe.mjs").write_text('import {' + imports + '} from "./typed.mjs";\n' + js + "\n".join(typed))
        check(["node", "probe.mjs"])
    (folder / "probe.rs").write_text("\n".join(rust + ["}"]))
    subprocess.run(["rustc", "--edition=2021", "probe.rs", "-o", "probe.exe"], cwd=folder, check=True)
    check([str(folder / "probe.exe")])


def verify(tsc=None):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        compare(folder, actions, ORDERS, tsc)
        for bits in (8, 16, 32, 64, 128):
            for signed in (True, False):
                kind = ("i" if signed else "u") + str(bits)
                op = Action("sample", 31, (Role("state", Access.WRITE, layout="n:u8"),),
                            (Param("value", kind),), "state.n = 1")
                bound = 1 << (bits - int(signed))
                cases = [("sample", ["state"], "value", value,
                          "1f" + value.to_bytes(bits // 8, "little", signed=signed).hex() + " 101")
                         for value in (-bound if signed else 0, bound - 1)]
                compare(folder, (op,), cases, tsc)


if __name__ == "__main__":
    verify(sys.argv[1])
    print("25 expected plans matched in JS, TypeScript and Rust")
