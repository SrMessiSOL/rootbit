"""Exercise the same physical helper from different caller frames."""
from importlib.util import find_spec
from struct import pack, pack_into
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle
from tools.check_writes import decode

MAX = (1 << 64) - 1


def freight(extra=False, external=False):
    # Pack at ten successive stations. Apply a charge from one of eight
    # zones and add the handling charge held live by the second caller.
    source = """program freight
checked integers
input tag:u8 zone:u64 units:u64
account bill mut owned zones:u64[8] cost:u64
"""
    if external:
        receipts = "".join(f"account receipt{i} id:u64\n" for i in range(4))
        source = source.replace("account bill", receipts+"account bill")
    if extra:
        source += "let handling:u64 = units + 1\n"
    source += "let selected:u64 = zone\nvar x:u64 = units\n"
    for station in range(10):
        source += f"x = (x + {station+2}) * {station+3}\n"
    source += "let charge:u64 = bill.zones[selected]\nx = charge + x\n"
    for fee in range(30, 40):
        source += f"x = x + {fee}\n"
    source += "bill.cost = x" + (" + handling" if extra else "") + "\naccept\n"
    return source


def schedule(extra=False):
    source = """program schedule
checked integers
input tag:u8 day:u64 start:u64 hours:u8[7]
account desk mut owned total:u64
let selected:u64 = day
var x:u64 = start
"""
    for i in range(8):
        source += f"x = x * {2+i} + {7+i}\n"
    source += "let hours_today:u8 = hours[selected]\nx = u64(hours_today) + x\n"
    for i in range(10):
        source += f"x = x + {60+i}\n"
    source += "desk.total = x" + (" + 1" if extra else "") + "\naccept\n"
    return source


BILL = [(1, freight()), (2, freight(True))]
REVERSED = [(1, freight(True)), (2, freight())]
WEEK = [(1, schedule()), (2, schedule(True))]
LOAD = [(1, freight(external=True)),
        (2, freight(external=True).replace("bill.cost = x", "bill.cost = x + 1"))]
POLICY = dict(typed_ranges=True, register_alloc=True, outline=True)


def linked(routes, *, allocate=True):
    policy = dict(POLICY, register_alloc=allocate)
    image = bundle(routes, **policy)
    report = check_bundle(routes, image, numeric=True, **policy)
    a, b = [h["numeric_sites"][0] for h in report["handlers"]]
    assert a["pc"] == b["pc"] and a["callee"] == b["callee"]
    assert a["call_pc"] != b["call_pc"]
    return image, a, b


@unittest.skipUnless(find_spec("z3"), "install z3-solver")
class CallSites(unittest.TestCase):
    def test_physical_frame(self):
        for routes, bias in ((BILL, -16), (REVERSED, 16)):
            for allocate in (False, True):
                _, a, b = linked(routes, allocate=allocate)
                self.assertEqual((a["frame_bias"], b["frame_bias"]), (0, bias))
        for routes, expected in ((WEEK, (1, 7, None)), (LOAD, (8, 8, "bill"))):
            _, a, b = linked(routes)
            self.assertNotEqual(a["base_pc"], b["base_pc"])
            self.assertEqual((a["width"], a["capacity"], a["account"]), expected)

    def test_altered_frame_exports_and_rejection(self):
        image, a, b = linked(BILL)
        code = decode(image)
        call = b["call_pc"]
        guard = b["guard_pc"]
        reject = guard + code[guard][3] + 1
        export = next(j for j in range(b["pc"], len(code))
                      if code[j][0] == 0x7b and code[j+1][0] == 0xb7 and code[j+1][1] == 0)
        for pc, byte in ((call-1, 4), (call, 4), (call+1, 2), (call+3, 2),
                         (a["call_pc"]+3, 2), (guard, 4), (reject, 4),
                         (export, 2), (export+1, 4)):
            damaged = bytearray(image)
            damaged[120+pc*8+byte] ^= 8
            with self.subTest(pc=pc), self.assertRaises(ValueError) as ex:
                check_bundle(BILL, bytes(damaged), numeric=True, **POLICY)
            self.assertNotIn("image differs from link recipe", str(ex.exception))

        # Replacing an interior word with a call to an error block
        # must fail even when the target is a valid instruction.
        damaged = bytearray(image)
        pack_into("<BBhi", damaged, 120+8*b["pc"], 0x85, 16, 0, reject-b["pc"]-1)
        with self.assertRaisesRegex(ValueError, "unexpected instruction|alternate shared"):
            check_bundle(BILL, bytes(damaged), numeric=True, **POLICY)

    def test_indirect_reload(self):
        for routes in (WEEK, LOAD):
            image, a, _ = linked(routes)
            pc = a["pc"]-2
            self.assertEqual(decode(image)[pc][:3], (0x79, 4, 1))
            damaged = bytearray(image)
            pack_into("<h", damaged, 120+pc*8+2, -16)
            with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                check_bundle(routes, bytes(damaged), numeric=True, **POLICY)


def replay(image, initial, messages, count):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    vm = LiteSVM()
    payer = Keypair.from_seed(bytes([12])*32)
    program = Pubkey.from_bytes(bytes([13])*32)
    keys = [Pubkey.from_bytes(bytes([i+14])*32) for i in range(count)]
    vm.add_program(program, image)
    vm.airdrop(payer.pubkey(), 10**9)
    for k in keys:
        vm.set_account(k, Account(10**8, initial if k == keys[-1] else bytes(8), program))
    saved = [vm.get_account(k) for k in keys[:-1]]
    metas = [AccountMeta(k, False, k == keys[-1]) for k in keys]
    ix = [Instruction(program, msg, metas) for msg in messages]
    tx = Transaction.new_signed_with_payer(ix, payer.pubkey(), [payer], vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    assert [vm.get_account(k) for k in keys[:-1]] == saved
    status = (result.err().index, str(result.err())) if failed else None
    return (status, vm.get_account(keys[-1]), meta.fee(), meta.return_data()), meta.compute_units_consumed()


def histories(routes):
    week = routes is WEEK
    limit = 7 if week else 8
    table = bytes(range(1, 8)) if week else pack("<8Q", *range(1, 9))
    initial = (b"" if week else table) + pack("<Q", 91)
    for tag in (1, 2):
        def msg(index, amount):
            return pack("<BQQ", tag, index, amount) + (table if week else b"")
        for slot in (0, limit-1):
            x = 5
            if week:
                for i in range(8):
                    x = x*(2+i) + 7+i
                x += slot+1 + sum(range(60, 70)) + (tag-1)
            else:
                for i in range(10):
                    x = (x+i+2)*(i+3)
                x += slot+1 + sum(range(30, 40)) + (tag-1)*(1 if routes is LOAD else 6)
            yield initial, [msg(slot, 5)], None, initial[:-8]+pack("<Q", x)
        yield initial, [msg(limit, 1)], 13, initial
        yield initial, [msg(MAX, MAX)], 11, initial
        yield initial, [msg(0, 1), msg(MAX, 1)], 13, initial


def costs(routes):
    baseline = bundle(routes, register_alloc=True, typed_ranges=True)
    check_bundle(routes, baseline, numeric=True, register_alloc=True, typed_ranges=True)
    shared = linked(routes)[0]
    assert len(shared) < len(baseline)
    cu = []
    for initial, messages, error, expected in histories(routes):
        (old, x), (new, y) = [replay(z, initial, messages, 5 if routes is LOAD else 1)
                              for z in (baseline, shared)]
        assert old == new and new[1].data == expected, (old, new, expected)
        if error is None:
            assert new[0] is None
        else:
            assert new[0][0] == len(messages)-1 and f"Custom({error})" in new[0][1]
        cu.append((x, y))
    return len(baseline), len(shared), sum(x for x, _ in cu), sum(y for _, y in cu), max(y-x for x, y in cu)


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "install solders and z3-solver")
class SignedReplay(unittest.TestCase):
    def test_programs(self):
        for routes in (BILL, WEEK, LOAD):
            before, after, x, y, worst = costs(routes)
            self.assertLess(after, before)
            self.assertLessEqual(worst, 20)
            self.assertLessEqual(y, x+100)


if __name__ == "__main__":
    for name, routes in (("freight", BILL), ("schedule", WEEK), ("receipts", LOAD)):
        print(name, *costs(routes))
