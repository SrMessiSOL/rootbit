"""Replay signed synthetic messages on two local LiteSVM instances. No RPC."""

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import io
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import zipfile

from solders.account import Account
from solders.instruction import Instruction, AccountMeta
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PIN = "688a2f937f10b8b705950cc433ab763c04ada36e"
WAD = 10**18
PID = Pubkey.from_string("6TvznH3B2e3p2mbhufNBpgSrLx6UkgvxtVQvopEZ2kuH")
PAYER = Keypair.from_seed(bytes([37]) * 32)
MANAGER = Keypair.from_seed(bytes([38]) * 32)
MARKET, RESERVE, OTHER = [Pubkey.from_bytes(bytes([n]) * 32) for n in (50, 51, 52)]
ERRORS = {
    "custom.16": 0,
    "custom.17": 11,
    "custom.18": "InvalidAccountData",
    "custom.19": 4,
    "custom.20": 13,
    "size.market": "InvalidAccountData",
    "size.reserve": "InvalidAccountData",
    "owner.reserve": 5,
    "owner.market": 5,
    "signer.manager": 12,
}
CONFIG = (80, 60, 5, 70, 0, 5, 30, 5000, 9000, 20)


def config(values):
    return struct.pack("<7BQQB", *values)


@dataclass(frozen=True)
class Trial:
    name: str
    tag: int
    payload: bytes
    fault: str = ""


def trials(transfer):
    rng = random.Random(80817)
    successors = random.Random(80818)
    for i in range(64):
        ltv = rng.randrange(100)
        rates = sorted(rng.randrange(256) for _ in range(3))
        values = [
            rng.randrange(101),
            ltv,
            rng.randrange(101),
            rng.randint(ltv + 1, 100),
            *rates,
            rng.randrange(WAD),
            rng.randrange(WAD),
            rng.randrange(101),
        ]
        yield Trial(f"valid-{i}", 14, config(values))
        if transfer:
            yield Trial(f"new-key-{i}", 1, successors.randbytes(32))
    for values in (
        (0, 0, 0, 1, 0, 0, 0, 0, 0, 0),
        (100, 99, 100, 100, 255, 255, 255, WAD - 1, WAD - 1, 100),
    ):
        yield Trial("boundary", 14, config(values))
    yield Trial("readonly-noop", 14, config(CONFIG), "readonly-noop")
    for index, value in (
        (0, 101),
        (1, 100),
        (2, 101),
        (3, 60),
        (3, 101),
        (4, 6),
        (5, 31),
        (7, WAD),
        (8, WAD),
        (9, 101),
    ):
        values = list(CONFIG)
        values[index] = value
        yield Trial(f"invalid-{index}-{value}", 14, config(values))
    for fault in (
        "unsigned",
        "wrong-authority",
        "wrong-market-owner",
        "market-version",
        "market-size",
        "market-zero",
        "readonly",
        "wrong-authority-unsigned",
        "trailing",
    ):
        if transfer:
            yield Trial(fault, 1, bytes(OTHER), fault)
        if fault != "readonly":
            yield Trial(fault, 14, config(CONFIG), fault)
    for fault in (
        "reserve-version",
        "reserve-stale",
        "reserve-zero",
        "reserve-size",
        "wrong-reserve-owner",
        "wrong-market-key",
        "readonly",
        "invalid-unsigned",
    ):
        vals = list(CONFIG)
        if fault == "readonly":
            vals[0] = 51
        if fault == "invalid-unsigned":
            vals[0] = 101
        yield Trial(fault, 14, config(vals), fault)


def state(trial):
    random_bytes = random.Random(229).randbytes
    market = bytearray(random_bytes(258))
    reserve = bytearray(random_bytes(571))
    market[0] = reserve[0] = 1
    market[2:34] = bytes(MANAGER.pubkey())
    reserve[9] = 1
    reserve[10:42] = bytes(MARKET)
    reserve[299:323] = config(CONFIG)
    f = trial.fault
    if f.startswith("wrong-authority"):
        market[2:34] = bytes(OTHER)
    if f == "wrong-market-key":
        reserve[10:42] = bytes(OTHER)
    if f == "reserve-stale":
        reserve[9] = 2
    for name, data in [("market", market), ("reserve", reserve)]:
        if f == name + "-version":
            data[0] = 2
        if f == name + "-zero":
            data[0] = 0
        if f == name + "-size":
            data.pop()
    return {
        MARKET: Account(10**8, bytes(market), SYSTEM if f == "wrong-market-owner" else PID),
        RESERVE: Account(10**8, bytes(reserve), SYSTEM if f == "wrong-reserve-owner" else PID),
        PAYER.pubkey(): Account(10**9, b"", SYSTEM),
        MANAGER.pubkey(): Account(10**8, b"", SYSTEM),
    }


def run(binary, trial, *, readonly=False):
    vm = LiteSVM()
    vm.add_program(PID, binary)
    initial = state(trial)
    for key, account in initial.items():
        vm.set_account(key, account)
    signer = not trial.fault.endswith("unsigned")
    writable = not readonly and not trial.fault.startswith("readonly")
    metas = [
        AccountMeta(MARKET, False, writable if trial.tag == 1 else True),
        AccountMeta(MANAGER.pubkey(), signer, trial.tag == 14),
    ]
    if trial.tag == 14:
        metas.insert(0, AccountMeta(RESERVE, False, writable))
    data = bytes([trial.tag]) + trial.payload + (b"x" if trial.fault == "trailing" else b"")
    instruction = Instruction(PID, data, metas)
    tx = Transaction.new_signed_with_payer(
        [instruction],
        PAYER.pubkey(),
        [PAYER, MANAGER] if signer else [PAYER],
        vm.latest_blockhash(),
    )
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    assert not any(meta.inner_instructions())
    actual = {key: vm.get_account(key) for key in initial}
    assert actual[PAYER.pubkey()] == Account(10**9 - meta.fee(), b"", SYSTEM)
    if failed:
        assert all(actual[k] == initial[k] for k in initial if k != PAYER.pubkey())
    else:
        changed, start = (RESERVE, 299) if trial.tag == 14 else (MARKET, 2)
        assert all(actual[k] == initial[k] for k in initial if k not in (PAYER.pubkey(), changed))
        account = initial[changed]
        expected = account.data[:start] + trial.payload + account.data[start + len(trial.payload) :]
        assert actual[changed] == Account(account.lamports, expected, account.owner)
    return bytes(tx), actual, str(result.err()) if failed else None, meta.compute_units_consumed()


def permission_trials():
    # Additional read-only variants. Leave the original cohort intact.
    for trial in trials(True):
        if not trial.fault.startswith("readonly"):
            yield trial
    yield Trial("owner-noop", 1, bytes(MANAGER.pubkey()))


def replay(out, development, *, readonly=False):
    from rb.dispatch import bundle

    upstream = (out / "spl_token_lending.so").read_bytes()
    print("upstream", len(upstream), hashlib.sha256(upstream).hexdigest())
    config_source = (HERE / "modify_reserve_config.root").read_text()
    owner_source = (HERE / "set_market_owner.root").read_text()
    if not development:
        try:
            bundle([(1, owner_source)], errors=ERRORS)
        except ValueError as exc:
            assert "unknown result type" in str(exc), exc
            print("frozen pubkey assignment", exc)
        else:
            raise AssertionError("frozen pubkey limitation disappeared")
    versions = {14: config_source}
    config_args = {"errors": ERRORS}
    if development:
        versions = {
            14: (HERE / "modify_reserve_config_ordered.root").read_text(),
            1: (HERE / "set_market_owner_ordered.root").read_text(),
        }
        config_args = {
            "errors": {**ERRORS, "custom.21": 12, "custom.22": "UninitializedAccount"},
            "allow_trailing_input": True,
        }
    combined = bundle(list(versions.items()), **config_args)
    binaries = {tag: combined for tag in versions}
    print("rootbit", list(versions), len(combined), hashlib.sha256(combined).hexdigest())
    counts = Counter()
    reasons = Counter()
    costs = {key: [] for key in versions}
    for trial in (permission_trials() if readonly else trials(development)):
        msg, accounts, error, cu = run(upstream, trial, readonly=readonly)
        other, state, reason, units = run(binaries[trial.tag], trial, readonly=readonly)
        assert msg == other
        if readonly:
            category = "unchanged" if not error else (
                "vm-data-change" if "ReadonlyDataModified" in error else "early-error"
            )
            reasons[trial.tag, category] += 1
        if error == reason and accounts == state:
            counts[trial.tag, "rejected" if error else "success"] += 1
            if not error:
                costs[trial.tag].append((cu, units))
        else:
            category = "error" if accounts == state and error and reason else "behavior"
            counts[trial.tag, category] += 1
            print(trial.tag, trial.name, category, error, reason)
    for tag, values in costs.items():
        print("success CU", tag, [(min(col), max(col)) for col in zip(*values)])
    print(dict(counts))
    expected_count = 166 if development else 93
    if readonly:
        print("original read-only outcomes", dict(reasons))
        assert reasons == {
            (14, "unchanged"): 1, (14, "vm-data-change"): 66, (14, "early-error"): 24,
            (1, "unchanged"): 1, (1, "vm-data-change"): 65, (1, "early-error"): 7,
        }
        expected_count = 164
    assert sum(counts.values()) == expected_count
    if any(k[1] in ("error", "behavior") for k in counts):
        sys.exit(1)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    args = argparse.ArgumentParser()
    args.add_argument("out", type=Path)
    args.add_argument("--development", action="store_true")
    args.add_argument("--readonly", action="store_true", help="additional permissions suite, requires --development")
    options = args.parse_args()
    if options.readonly and not options.development:
        args.error("--readonly requires --development")
    if options.development:
        sys.path.insert(0, str(REPO))
        replay(options.out, True, readonly=options.readonly)
    else:
        archive = subprocess.check_output(["git", "archive", "--format=zip", PIN, "rb"], cwd=REPO)
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(io.BytesIO(archive)) as files:
                files.extractall(tmp)
            sys.path.insert(0, tmp)
            replay(options.out, False)
