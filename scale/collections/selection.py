"""Signed scaling grid for direct selections and scans of a packed table."""
from hashlib import sha256
import json
from struct import pack

from rb.dispatch import bundle
from tools.check_bundle import check_bundle


CAPACITIES = (2, 4, 8, 16, 32, 64)
LARGE_CAPACITIES = (2042, 2043, 2048, 4096)
COUNTS = (1, 4, 8)
OPTIONS = dict(decode_first=True, typed_ranges=True, register_alloc=True)


def source(cap, scan):
    # A courier prices a route using two adjacent words. A calibration lab
    # first reconciles the entire catalog and unpacks a saved selection.
    check = f"""var sum:u64 = 0
for i in 0..{cap}
    sum = sum + load64(table, i * 16)
done
require sum == {cap*(cap+1)//2} else 70
""" if scan else ""
    selection = f"let slot:u64 = index % {cap}" if scan else f"require index < {cap} else 71"
    slot = "slot" if scan else "index"
    return f"""program {'calibration' if scan else 'courier'}
checked integers
input tag:u8 factor:u64
account table owned entries:opaque{cap*16}
account jobs remaining group 8 job owned index:u64 total:u64
{check}for j in 0..len(jobs)
    var index:u64 = job.index
    {selection}
    let base:u64 = {slot} * 16
    let a:u64 = load64(table, base)
    let b:u64 = load64(table, base + 8)
    job.total = job.total + a + b * factor
    require factor != 99 else 72
done
accept
"""


def build(cap, scan, enabled):
    routes = [(3, source(cap, scan))]
    opts = dict(OPTIONS, record_bounds=enabled)
    image = bundle(routes, **opts)
    report = check_bundle(routes, image, reads=True, **opts)
    accesses = report["handlers"][0]["scalar_reads"]
    kinds = (["record"]*int(scan)+["selected"]*2) if enabled else ["guarded"]*len(accesses)
    if [s["kind"] for s in accesses] != kinds or len(accesses) != 2+int(scan):
        raise AssertionError(("wrong check coverage", cap, scan, accesses))
    if enabled and accesses[-1].get("base_from") != accesses[-2]["pc"]:
        raise AssertionError("lost validated address")
    return image, accesses


def replay(image, cap, count, scan):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

    payer = Keypair.from_seed(bytes([41])*32)
    pid, table, *jobs = [Pubkey.from_bytes(bytes([n])*32) for n in range(42, 45+count)]
    data = b"".join(pack("<2Q", i+1, 3*i+2) for i in range(cap))
    bank = LiteSVM()
    bank.add_program(pid, image)
    bank.airdrop(payer.pubkey(), 10**9)
    bank.set_account(table, Account(10**8, data, pid))
    # Last position first, then a descending permutation with wraparound.
    indexes = [(cap-1-i) % cap + (cap*5 if scan else 0) for i in range(count)] + [cap]
    totals = [0]*len(jobs)

    def record(i):
        return Account(10**8, pack("<2Q", indexes[i], totals[i]), pid)

    for i, key in enumerate(jobs):
        bank.set_account(key, record(i))
    cases = [("first", [1], None), ("second", [2], None),
             ("two calls", [3, 4], None), ("late rollback", [5, 99], (1, 72)),
             ("bound", [6], None if scan else (0, 71)), ("recovery", [7], None)]
    result = []
    for label, factors, error in cases:
        ids = list(range(count))
        if label == "bound":
            ids[-1] = count
        metas = [AccountMeta(table, False, False)] + [AccountMeta(jobs[i], False, True) for i in ids]
        calls = [Instruction(pid, pack("<BQ", 3, f), metas) for f in factors]
        tx = Transaction.new_signed_with_payer(calls, payer.pubkey(), [payer], bank.latest_blockhash())
        prior = bank.get_balance(payer.pubkey())
        res = bank.send_transaction(tx)
        failed = isinstance(res, FailedTransactionMetadata)
        if failed != bool(error):
            raise AssertionError((label, error, res))
        if failed:
            if res.err() != TransactionErrorInstructionError(error[0], InstructionErrorCustom(error[1])):
                raise AssertionError((label, res.err()))
        else:
            for i in ids:
                row = indexes[i] % cap
                totals[i] += len(factors)*(row+1) + sum(factors)*(3*row+2)
        meta = res.meta() if failed else res
        if (bank.get_account(table) != Account(10**8, data, pid)
                or any(bank.get_account(key) != record(i) for i, key in enumerate(jobs))
                or prior-bank.get_balance(payer.pubkey()) != meta.fee() or any(meta.inner_instructions())
                or meta.return_data().data or any(s.startswith("Program log:") for s in meta.logs())):
            raise AssertionError(("wrong state or effects", label, cap, count))
        result.append(dict(case=label, error=error, fee=meta.fee(), state=list(totals),
                           cu=meta.compute_units_consumed()))
        bank.expire_blockhash()
    return result


def measure(caps=CAPACITIES, counts=COUNTS):
    rows = []
    for scan in (False, True):
        for cap in caps:
            old, _ = build(cap, scan, False)
            new, sites = build(cap, scan, True)
            if len(new) >= len(old):
                raise AssertionError(("no size saving", scan, cap))
            for count in counts:
                a, b = replay(old, cap, count, scan), replay(new, cap, count, scan)
                for x, y in zip(a, b, strict=True):
                    if dict(x, cu=y["cu"]) != y or y["cu"] > x["cu"]:
                        raise AssertionError(("case regression", cap, count, x, y))
                if a[0]["cu"] <= b[0]["cu"]:
                    raise AssertionError("first call must improve")
                rows.append(dict(workload="calibration" if scan else "courier", capacity=cap,
                                 jobs=count, old_bytes=len(old), new_bytes=len(new),
                                 old_sha=sha256(old).hexdigest(), new_sha=sha256(new).hexdigest(),
                                 checks=sites, control=a, selected=b))
    return rows


def summary(rows):
    print("## Scaling across packed records and writable accounts\n")
    print("Signed LiteSVM transactions, checked control versus record bounds. "
          "CU totals cover six consecutive transactions per row, including rollback.\n")
    print("| Program | Records | Jobs | Bytes before | Bytes after | CU before | CU after | Faster | Slower |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for row in rows:
        a = [v["cu"] for v in row["control"]]
        b = [v["cu"] for v in row["selected"]]
        delta = [x-y for x, y in zip(a, b, strict=True)]
        data = [row[k] for k in ("workload", "capacity", "jobs", "old_bytes", "new_bytes")]
        data.extend([sum(a), sum(b), sum(v > 0 for v in delta), sum(v < 0 for v in delta)])
        print("| " + " | ".join(map(str, data)) + " |")
    print()


if __name__ == "__main__":
    from argparse import ArgumentParser
    from pathlib import Path

    parser = ArgumentParser()
    parser.add_argument("--summary", type=Path)
    report = parser.parse_args().summary
    if report:
        summary(json.loads(report.read_text(encoding="utf-8")))
    else:
        print(json.dumps(measure(CAPACITIES + LARGE_CAPACITIES), indent=2))
