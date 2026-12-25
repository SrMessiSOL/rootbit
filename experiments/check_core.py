"""From experiments/, run python check_core.py with solders 0.29.0 installed."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / "migration"))
from replay import account, run, vm, PID, Pubkey

base = Path(__file__).resolve().parent
example = base / "examples/quota.rbt"
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    subprocess.run(["cargo", "build", "--offline", "--locked", "--manifest-path",
                    base / "compiler/Cargo.toml", "--target-dir", root], check=True)
    exe = root / "debug" / ("rootbit-next.exe" if os.name == "nt" else "rootbit-next")
    elf = root / "quota.so"
    subprocess.run([exe, "build", example, elf], check=True)
    bank = vm(elf.read_bytes())
    maximum = 2**64 - 1
    for available, used, amount, expected in [
        (9, 2, 4, (5, 6)), (5, 0, 5, (0, 5)), (maximum, 0, maximum, (0, maximum)),
        (1, 1, 0, None), (1, 1, 2, None), (1, maximum, 1, None),
    ]:
        before = account(struct.pack("<QQ", available, used))
        err, after = run(bank, before, struct.pack("<Q", amount))
        want = before if expected is None else account(struct.pack("<QQ", *expected))
        if after != want or err != ("[0,1]" if expected is None else None):
            raise AssertionError((available, used, amount, err, after))
    payload = struct.pack("<Q", 1)
    for owner, writable, data, ix in [
        (Pubkey.default(), True, struct.pack("<QQ", 2, 0), payload),
        (PID, False, struct.pack("<QQ", 2, 0), payload),
        (PID, True, bytes(15), payload), (PID, True, bytes(16), payload[:-1]),
    ]:
        before = account(data, owner)
        if run(bank, before, ix, writable) != ("[0,1]", before):
            raise AssertionError("ABI rejection mismatch")
    source = example.read_text()
    path = root / "test.rbt"
    for old, new in [("used:", "available:"), ("state.used", "state.missing"),
                     ("&mut Limits", "&mut Unknown"), ("amount: u64", "amount: u32"),
                     ("amount: u64", "state: u64"), ("amount > 0", "amount > 18446744073709551616")]:
        path.write_text(source.replace(old, new))
        r = subprocess.run([exe, "lower", path], capture_output=True)
        if r.returncode != 1 or not r.stderr:
            raise AssertionError((old, new, r))
    path.write_text(source.replace("available", "left").replace("used", "spent")
                   .replace("amount", "delta").replace("consume", "record"))
    renamed = root / "renamed.so"
    subprocess.run([exe, "build", path, renamed], check=True)
    if renamed.read_bytes() != elf.read_bytes():
        raise AssertionError("renaming changed code")
    print("10 signed local executions, 6 compile rejections, 1 rename check passed")

