"""Fresh, matched Rootbit / assembly controls and a separate historical catalog."""
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata

from rb import ir
from rb.compiler import compile_program
from rb.sbpf import elf

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "suite"


def catalog():
    data = json.loads(Path(__file__).with_name("languages.json").read_text())
    for key in ("archive", "signed_archive"):
        target = data[key]
        raw = (ROOT / target["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != target["file_sha256"]:
            raise ValueError("unexpected archived results")
        history = json.loads(raw)
        if history["inputs_sha256"] != target["inputs_sha256"]:
            raise ValueError("unexpected archived corpus")
        metrics = history["aggregate"]["metrics"]
        if set(metrics) - {p["archive_id"] for p in data["profiles"]}:
            raise ValueError("unmapped archive result")
        target["metrics"] = metrics
    return data


def images(group):
    folder = SUITE / "src" / group
    source = (folder / "program.root").read_text()
    yield "Rootbit v4", compile_program(ir.encode(source), compact_math=True,
                                         register_alloc=True, typed_ranges=True)[0]
    rows = [line for line in (folder / "hand.asm").read_text().splitlines() if not line.endswith(":")]
    code = b"".join(bytes.fromhex(" ".join(row.split()[1:9])) for row in rows)
    if len(code) != 8 * len(rows):
        raise ValueError("incorrect assembly listing")
    yield "sBPF assembly", elf(code)


def invoke(image, vector, bad):
    op, _, x, y, z, v, expected = map(int, vector)
    pid = Pubkey.from_bytes(bytes([42]) * 32)
    payer = Keypair.from_seed(bytes([33]) * 32)
    state = Keypair.from_seed(bytes([34]) * 32).pubkey()
    vm = LiteSVM()
    vm.add_program(pid, image)
    vm.airdrop(payer.pubkey(), 10**9)
    initial = pack("<QQ", 43 if bad == 2 else 42, 10001 if bad == 3 else v)
    owner = payer.pubkey() if bad == 1 else pid
    vm.set_account(state, Account(10**7, initial, owner))
    message = pack("<BQQQQ", 2 if bad == 4 else 1, 4 if bad == 5 else op,
                   0 if bad == 6 else x, y, 0 if bad == 7 else z)
    ix = Instruction(pid, message, [AccountMeta(state, False, bad != 8)])
    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
    res = vm.send_transaction(tx)
    failed = isinstance(res, FailedTransactionMetadata)
    meta = res.meta() if failed else res
    account = vm.get_account(state)
    if (failed != bool(bad) or account.data != (initial if bad else pack("<QQ", 42, expected))
            or account.owner != owner or account.lamports != 10**7 or any(meta.inner_instructions())):
        raise ValueError(f"auxiliary control failure {vector}, negative {bad}")
    return meta.compute_units_consumed()


def paired():
    # Same 224 good messages and 64 negative controls as suite/harness.
    vectors = defaultdict(list)
    with (SUITE / "vectors.csv").open() as f:
        for group, operation, *vector in csv.reader(f):
            vectors[group].append((operation, vector))
    archived = defaultdict(dict)
    with (SUITE / "results.csv").open() as f:
        for r in csv.DictReader(f):
            archived[r["impl"]][r["group"], r["operation"], r["case"]] = int(r["cu"])
    result = []
    for group, rows in vectors.items():
        for impl, image in images(group):
            samples = []
            for i, (operation, vector) in enumerate(rows):
                value = invoke(image, vector, 0)
                samples.append(value)
                if impl == "sBPF assembly" and archived["assembly"][group, operation, vector[1]] != value:
                    raise ValueError(f"assembly VM calibration changed for {group}")
                if i == 0:
                    for bad in range(1, 9):
                        invoke(image, vector, bad)
            result.append(dict(group=group, name=impl, mean=round(mean(samples), 4),
                               size=len(image), success=len(rows), rejected=8,
                               sha256=hashlib.sha256(image).hexdigest()))
    keys = {(g, o, v[1]) for g, rows in vectors.items() for o, v in rows}
    if len(vectors) != 8 or len(keys) != 224 or any(set(values) != keys for values in archived.values()):
        raise ValueError("unmatched auxiliary vectors")
    return dict(live=result, historical_mean_cu={k: round(mean(v.values()), 4)
                                                 for k, v in archived.items()})
