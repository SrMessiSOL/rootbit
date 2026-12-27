"""Measure each axis alone and in combination using signed local transactions."""
from hashlib import sha256
import json
from struct import pack
from unittest.mock import patch

from rb.dispatch import bundle
from tools.check_bundle import check_bundle

SCALE = 10**18
OPTIONS = dict(decode_first=True, register_alloc=True, typed_ranges=True,
               compact_math=True, record_bounds=True)
# capacity, writable accounts, checked adjustments, instruction selectors
GRID = ((4, 1, 0, 1), (4096, 1, 0, 1), (4, 4, 0, 1), (4, 1, 4, 1),
        (4, 1, 0, 4), (64, 2, 2, 2), (4096, 4, 4, 4))
EXPONENTS = (0, 1, 2, 7, 8, 255, 256, 32768, 65535)


def source(cap, jobs, steps, tag):
    # A lab reads a retention coefficient from the last row of a catalog,
    # then applies the aged reading to independent instruments.
    helpers = "".join(f"fn adjust{i}(v:u64) -> u64 = v + {i+1}\n" for i in range(steps))
    accounts = "".join(f"account gauge{i} mut owned reading:u64\n" for i in range(jobs))
    expr = f"product + {tag}"
    for i in range(steps):
        expr = f"adjust{i}({expr})"
    updates = "".join(f"gauge{i}.reading = gauge{i}.reading + delta\n" for i in range(jobs))
    return f"""program age{tag}
checked integers
fn scaled(a:u64,b:u64) -> u64 = u64(u128(a)*u128(b)/u128({SCALE}))
{helpers}input tag:u8 index:u64 periods:u64
account table owned coefficients:opaque{8*cap}
{accounts}var slot:u64 = index
require slot < {cap} else 71
let rate:u64 = load64(table, slot * 8)
require rate <= {SCALE} else 72
require periods <= 65535 else 73
var product:u64 = {SCALE}
var factor:u64 = rate
var remaining:u64 = periods
for bit in 0..16
    if remaining == 0
        break
    end
    if remaining % 2 == 1
        product = scaled(product, factor)
    end
    factor = scaled(factor, factor)
    remaining = remaining / 2
done
let delta:u64 = {expr}
{updates}require periods != 13 else 74
accept
"""


def power(x, n, scale):
    value = scale
    while n:
        if n & 1:
            value = value*x//scale
        x = x*x//scale
        if max(value, x) >= 1 << 64:
            raise OverflowError
        n >>= 1
    return value


def build(config):
    cap, jobs, steps, selectors = config
    routes = [(t, source(cap, jobs, steps, t)) for t in range(1, selectors+1)]
    # Isolate this pass. Both images include all other range optimizations.
    with patch("rb.scaled_products.sites", return_value={}):
        control = bundle(routes, **OPTIONS)
    image = bundle(routes, **OPTIONS)
    report = check_bundle(routes, image, reads=True, **OPTIONS)
    if any([s["kind"] for s in h["scalar_reads"]] != ["selected"] for h in report["handlers"]):
        raise AssertionError("unproved coefficient selection")
    return control, image


def replay(config, image):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError
    cap, jobs, steps, selectors = config
    payer = Keypair.from_seed(bytes([57])*32)
    program, table, *gauges = [Pubkey.from_bytes(bytes([i])*32) for i in range(58, 60+jobs)]
    vm = LiteSVM()
    vm.add_program(program, image)
    vm.airdrop(payer.pubkey(), 10**9)
    rate = SCALE-123456789012345
    catalog = Account(10**9, pack("<Q", SCALE+1)*(cap-1)+pack("<Q", rate), program)
    vm.set_account(table, catalog)
    metas = [AccountMeta(table, False, False)] + [AccountMeta(k, False, True) for k in gauges]
    def expected(i, total):
        return Account(10**8, pack("<Q", i+total), program)
    for i, key in enumerate(gauges):
        vm.set_account(key, expected(i, 0))
    cases = [(n, cap-1, None) for n in EXPONENTS]
    cases.extend([(1, cap, 71), (2, 0, 72), (65536, cap-1, 73), (13, cap-1, 74), (3, cap-1, None)])
    result, total = [], 0
    for i, (n, index, error) in enumerate(cases):
        tag = 1+i%selectors
        ix = Instruction(program, pack("<BQQ", tag, index, n), metas)
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        prior = vm.get_balance(payer.pubkey())
        res = vm.send_transaction(tx)
        failed = isinstance(res, FailedTransactionMetadata)
        if failed != bool(error) or (failed and res.err() != TransactionErrorInstructionError(
                0, InstructionErrorCustom(error))):
            raise AssertionError((config, n, error, res))
        if not failed:
            total += power(rate, n, SCALE) + tag + steps*(steps+1)//2
        meta = res.meta() if failed else res
        if (vm.get_account(table) != catalog or prior-vm.get_balance(payer.pubkey()) != meta.fee()
                or any(vm.get_account(key) != expected(i, total) for i, key in enumerate(gauges))
                or meta.return_data().data or any(meta.inner_instructions())
                or any(s.startswith("Program log:") for s in meta.logs())):
            raise AssertionError(("state or effects", config, n))
        result.append(dict(tag=tag, exponent=n, error=error, total=total, fee=meta.fee(),
                           cu=meta.compute_units_consumed()))
        vm.expire_blockhash()
    return result


def measure(grid=GRID):
    rows = []
    for config in grid:
        before, after = build(config)
        old, new = replay(config, before), replay(config, after)
        for a, b in zip(old, new, strict=True):
            if dict(a, cu=b["cu"]) != b or b["cu"] > a["cu"]:
                raise AssertionError((config, a, b))
        if len(after) >= len(before) or new[8]["cu"] >= old[8]["cu"]:
            raise AssertionError(("lost scale reduction", config))
        rows.append(dict(config=config, control_bytes=len(before), bytes=len(after),
                         control_sha256=sha256(before).hexdigest(), sha256=sha256(after).hexdigest(),
                         control=old, optimized=new))
    return rows


def summary(rows):
    print("### Fixed precision scaling (signed LiteSVM)")
    print("Records | Outputs | Adjustments | Selectors | ELF bytes before → after | CU exponent 0 | CU exponent 65535 | CU late rollback")
    print("---|---|---|---|---|---|---|---")
    for row in rows:
        pairs = [(row["control_bytes"], row["bytes"])]
        pairs.extend((row["control"][i]["cu"], row["optimized"][i]["cu"]) for i in (0, 8, -2))
        print(*row["config"], *(f"{a} → {b}" for a,b in pairs), sep=" | ")


if __name__ == "__main__":
    import sys
    if sys.argv[1:]:
        with open(sys.argv[1], encoding="utf-8") as f:
            summary(json.load(f))
    else:
        print(json.dumps(measure(), indent=2))
