"""Shared, independent observations of the ELF and signed VM transactions."""
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples" / "airdrop"))
import replay as f

check = f.check


def load(app):
    bundle = app / "generated"
    image = (bundle / "program.so").read_bytes()
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    digest = sha256(image).hexdigest()
    check(manifest["profile"] == "experimental" and manifest["elf_sha256"] == digest, "wrong ELF")
    check([h["tag"] for h in manifest["handlers"]] == list(range(5)), "unexpected selectors")
    report = dict(profile="experimental", elf_sha256=digest, elf_bytes=len(image),
                  solders=version("solders"), program=str(f.PID))
    return image, report


def set_slot(bank, slot):
    bank.vm.set_clock(f.Clock(slot, 0, 0, 0, slot))


def execute(bank, tx, steps, error=None):
    tx.verify()
    result = bank.vm.send_transaction(tx)
    failed = isinstance(result, f.FailedTransactionMetadata)
    expected = None if error is None else f.TransactionErrorInstructionError(
        0, f.InstructionErrorCustom(error))
    observed = result.err() if failed else None
    check(observed == expected, observed, expected)
    meta = result.meta() if failed else result
    check(meta.fee() == 10000 and meta.compute_units_consumed() > 0, "fee or compute")
    bank.fees += meta.fee()
    addresses = tx.message.account_keys
    trace = []
    for i, group in enumerate(meta.inner_instructions()):
        for entry in group:
            ix = entry.instruction()
            trace.append((i, entry.stack_height(), addresses[ix.program_id_index],
                          [addresses[k] for k in ix.accounts], bytes(ix.data)))
    wanted = [(i, 2, *call) for i, (_, calls) in enumerate(steps) for call in calls]
    check(trace == wanted, "ordered inner calls", trace, wanted)
    raw = bytes(tx)
    check(len(raw) <= 1232, "packet too large")
    return dict(tx_sha256=sha256(raw).hexdigest(), size=len(raw), error=error,
                fee=meta.fee(), cu=meta.compute_units_consumed(), cpis=len(trace))
