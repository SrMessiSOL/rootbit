"""Reconcile a shipment in two passes over writable inventory accounts.

A supervisor signs a manifest. Validate the requested quantity for each
lot in ascending serial order and stage a reservation. Charge the exact
aggregate price once. Load the staged amounts again, then commit them.
A frozen lot in the second pass or a later failed instruction must roll
back every earlier reservation, shipment, and manifest charge. The second
pass may reuse validated metadata but must observe current record data.
"""
import json
from struct import pack
from unittest.mock import patch

from rb.dispatch import bundle
from tools.check_bundle import check_bundle


SHIP = """program ship
checked integers
input tag:u8 quantity:u64
account manifest mut owned operator:pubkey credit:u64 shipped:u64
account supervisor signer
account lots remaining group 8 lot owned serial:u64 available:u64 price:u64 staged:u64 shipped:u64 frozen:u8
require supervisor.key == manifest.operator else 70
require quantity > 0 else 71
var previous:u64 = 0
var charge:u64 = 0
for i in 0..len(lots)
    require lot.serial > previous else 72
    previous = lot.serial
    require lot.staged == 0 else 73
    require quantity <= lot.available else 74
    charge = charge + lot.price * quantity
    lot.staged = quantity
done
require charge <= manifest.credit else 75
manifest.credit = manifest.credit - charge
for j in 0..len(lots)
    require lot.frozen == 0 else 76
    let moved:u64 = lot.staged
    lot.available = lot.available - moved
    lot.shipped = lot.shipped + moved
    lot.staged = 0
    manifest.shipped = manifest.shipped + moved
done
accept
"""
ROUTES = [(3, SHIP)]
OPTIONS = dict(decode_first=True, typed_ranges=True, register_alloc=True, record_bounds=True,
               errors={"duplicate.lots": 77, "mut.lot": 78, "owner.lot": 79, "size.lot": 80})

# Rows 0..7 are regular lots. 8 frozen, 9 malformed, 10 foreign,
# 11 foreign and malformed, 12 already staged, 13 overflowing price.
ALL = tuple(range(8))
HISTORY = (
    ("empty", [(1, ())], None),
    ("all eight", [(2, ALL)], None),
    ("subset", [(3, (0, 2, 4))], None),
    ("last frozen", [(1, (0, 3, 8))], (0, 76)),
    ("wrong order", [(1, (2, 0))], (0, 72)),
    ("duplicate", [(1, (1, 3, 1))], (0, 77)),
    ("insufficient credit", [(14, ALL)], (0, 75)),
    ("too few units", [(16, (0, 1))], (0, 74)),
    ("short record", [(1, (1, 9))], (0, 80)),
    ("foreign record", [(1, (1, 10))], (0, 79)),
    ("foreign before duplicate", [(1, (1, 10, 1))], (0, 79)),
    ("reservation before duplicate", [(1, (0, 12, 0))], (0, 73)),
    ("over capacity", [(1, tuple(range(9)))], (0, 1)),
    ("owner before size", [(1, (1, 11))], (0, 79)),
    ("read only", [(1, (0, -2))], (0, 78)),
    ("write permission before owner", [(1, (0, -11))], (0, 78)),
    ("zero before duplicate", [(0, (1, 1))], (0, 71)),
    ("reservation before foreign", [(1, (12, 10))], (0, 73)),
    ("checked cost", [(2, (3, 13))], (0, 11)),
    ("later instruction rollback", [(1, (1, 2)), (1, (0, 8))], (1, 76)),
    ("observe first instruction", [(1, (0, 1)), (15, (0, 1))], (1, 74)),
    ("success after rollback", [(1, (0, 1)), (2, (1, 2))], None),
    ("last position", [(4, (7,))], None),
)


def replay(image):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

    supervisor = Keypair.from_seed(bytes([90])*32)
    signer = supervisor.pubkey()
    program, manifest, *keys = [Pubkey.from_bytes(bytes([i])*32) for i in range(91, 107)]
    vm = LiteSVM()
    vm.add_program(program, image)
    vm.airdrop(signer, 10**9)
    credit, count = 500, [0]*len(keys)

    def expected():
        header = bytes(signer) + pack("<2Q", credit, sum(count))
        records = {manifest: Account(10**8, header, program)}
        for i, key in enumerate(keys):
            price = 2**64-1 if i == 13 else i+1
            data = pack("<5QB", i+1, 20+i-count[i], price, int(i == 12), count[i], i == 8)
            if i in (9, 11):
                data = data[:-1]
            records[key] = Account(10**8, data, signer if i in (10, 11) else program)
        return records

    for key, account in expected().items():
        vm.set_account(key, account)
    receipts = []
    for name, actions, error in HISTORY:
        instructions = []
        for quantity, lots in actions:
            metas = [AccountMeta(manifest, False, True), AccountMeta(signer, True, False)]
            metas.extend(AccountMeta(keys[abs(i)], False, i >= 0) for i in lots)
            instructions.append(Instruction(program, pack("<BQ", 3, quantity), metas))
        tx = Transaction.new_signed_with_payer(instructions, signer, [supervisor], vm.latest_blockhash())
        before = vm.get_balance(signer)
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        if failed != bool(error):
            raise AssertionError((name, error, result))
        if failed:
            if result.err() != TransactionErrorInstructionError(error[0], InstructionErrorCustom(error[1])):
                raise AssertionError((name, error, result.err()))
            meta = result.meta()
        else:
            # Independent end state. Staging and rollback are never simulated.
            for quantity, lots in actions:
                credit -= quantity * sum(i+1 for i in lots)
                for i in lots:
                    count[i] += quantity
            meta = result
        for key, record in expected().items():
            if vm.get_account(key) != record:
                raise AssertionError((name, key, "changed shipment data"))
        if any(meta.inner_instructions()) or before-vm.get_balance(signer) != meta.fee():
            raise AssertionError((name, "unexpected CPI or fee"))
        if any(line.startswith("Program log:") for line in meta.logs()) or meta.return_data().data:
            raise AssertionError((name, "unexpected application effect"))
        receipts.append(dict(case=name, error=error, fee=meta.fee(), credit=credit,
                             shipped=count[:8], cu=meta.compute_units_consumed()))
        vm.expire_blockhash()
    return receipts


def measure():
    with patch("rb.groups.reuse", return_value=False):
        control = bundle(ROUTES, **OPTIONS)
        control_proof = check_bundle(ROUTES, control, reads=True, **OPTIONS)
    if [p["validate"] for p in control_proof["handlers"][0]["group_passes"]] != [True, True]:
        raise AssertionError("missing control validation")
    image = bundle(ROUTES, **OPTIONS)
    proof = check_bundle(ROUTES, image, reads=True, **OPTIONS)
    passes = proof["handlers"][0]["group_passes"]
    if [p["validate"] for p in passes] != [True, False]:
        raise AssertionError("expected one metadata validation and two complete traversals")
    before, after = replay(control), replay(image)
    for old, new in zip(before, after, strict=True):
        if dict(old, cu=new["cu"]) != new or new["cu"] > old["cu"]:
            raise AssertionError(("shipment regression", old, new))
    if len(image) >= len(control) or sum(r["cu"] for r in after) >= sum(r["cu"] for r in before):
        raise AssertionError("no size or compute improvement")
    return dict(control=dict(bytes=len(control), receipts=before, proof=control_proof),
                optimized=dict(bytes=len(image), receipts=after, proof=proof))


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
