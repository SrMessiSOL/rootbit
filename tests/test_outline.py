"""Independent dispatch, relocation, frame and error checks for region sharing."""

from collections import Counter
from struct import iter_unpack, pack
import unittest

from rb import ir
from rb.dispatch import bundle
from rb.outline import share_regions
from rb.sbpf import Assembler, elf, FP

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


# Both operations count bins before and after restocking or dispatching.
WAREHOUSE = """program warehouse
checked integers
input tag:u8 units:u64
account stock mut owned bins:u64[6] slots:u64 free:u64
var used:u64 = 0
for aisle in 0..2
    for i in 0..3
        let count:u64 = stock.bins[aisle * 3 + i]
        require count <= 100 else 41
        if count > 0
            used = used + count
            require used <= stock.slots else 42
        end
    done
done
stock.free = stock.slots - used
require units > 0 else 43
let before:u64 = stock.bins[0]
{operation}
stock.bins[0] = after
var space:u64 = stock.slots
for j in 0..6
    let qty:u64 = stock.bins[j]
    require qty <= 100 else 44
    if qty > 0
        require qty <= space else 45
        space = space - qty
    end
done
stock.free = space
accept
"""

# Nonzero readings are individually calibrated before computing a sum or average.
SENSOR = """program sensor
checked integers
input tag:u8 limit:u64
account sensor mut owned raw:u64[5] divisor:u64 reading:u64
require limit > 0 else 51
var total:u64 = 0
var samples:u64 = 0
for i in 0..5
    if i == limit
        break
    end
    let value:u64 = sensor.raw[i]
    if value != 0
        require value <= 4095 else 52
        total = total + value * 1000 / sensor.divisor
        samples = samples + 1
    end
done
require samples > 0 else 53
sensor.reading = {value}
accept
"""

NATIVE = """program adjust
checked integers
input tag:u8 units:u64
account stock mut owned bins:u64[6] slots:u64 free:u64
native fn add(a:u64, b:u64) -> u64 = a + b
native fn twice(a:u64, b:u64) -> u64 = add(add(a,b),b)
stock.slots = twice(stock.{field}, units)
accept
"""

ROUTES = [
    (1, WAREHOUSE.format(operation="let after:u64 = before + units")),
    (2, WAREHOUSE.format(operation="let after:u64 = before - units")),
    (3, SENSOR.format(value="total / samples")),
    (4, SENSOR.format(value="total")),
    (5, NATIVE.format(field="slots")),
    (6, NATIVE.format(field="free")),
]
ERRORS = {"custom.41": 0, "custom.44": "InvalidAccountData", "custom.52": 97}


def cases():
    stock = (10, 0, 2, 3, 4, 1, 50, 30)
    for tag in (1, 2):
        yield tag, 0, stock, "Custom(43)", stock
        yield tag, 2, stock, None, ((12 if tag == 1 else 8), *stock[1:-1], (28 if tag == 1 else 32))
        for invalid, reason in (
            ((10, 0, 2, 3, 4, 101, 50, 0), "Custom(0)"),
            ((*stock[:6], 18, 0), "Custom(42)"),
        ):
            yield tag, 2, invalid, reason, invalid
    yield 1, 91, stock, "InvalidAccountData", stock
    yield 1, 31, stock, "Custom(45)", stock
    yield 2, 11, stock, "Custom(11)", stock
    for tag in (3, 4):
        for limit, raw, divisor, reason in (
            (0, (1, 2, 3, 4, 5), 10, "Custom(51)"),
            (1, (6, 9999, 0, 0, 0), 7, None),
            (2, (6, 9999, 0, 0, 0), 7, "Custom(97)"),
            (5, (0, 0, 0, 0, 0), 7, "Custom(53)"),
            (5, (0, 5, 0, 8, 6), 0, "Custom(11)"),
            (5, (0, 5, 0, 8, 6), 9, None),
            (6, (1, 2, 3, 4, 5), 13, None),
        ):
            initial = (*raw, divisor, 1234)
            expected = initial
            if reason is None:
                readings = [value * 1000 // divisor for value in raw[:limit] if value]
                result = sum(readings) // len(readings) if tag == 3 else sum(readings)
                expected = (*raw, divisor, result)
            yield tag, limit, initial, reason, expected
    for tag in (5, 6):
        yield tag, 5, stock, None, (*stock[:6], 60 if tag == 5 else 40, 30)
        yield tag, 1 << 63, stock, "Custom(11)", stock
    yield 99, 5, stock, "Custom(8)", stock


def run(binary, *, tag=None, arg=0, words=()):
    vm = LiteSVM()
    program = Pubkey.from_bytes(bytes([19]) * 32)
    account = Pubkey.from_bytes(bytes([20]) * 32)
    payer = Keypair.from_seed(bytes([21]) * 32)
    vm.add_program(program, binary)
    vm.airdrop(payer.pubkey(), 10**9)
    metas, data = [], b""
    if tag is not None:
        data = pack("<BQ", tag, arg)
        metas = [AccountMeta(account, False, True)]
        vm.set_account(account, Account(10**8, pack(f"<{len(words)}Q", *words), program))
    ix = Instruction(program, data, metas)
    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
    response = vm.send_transaction(tx)
    failed = isinstance(response, FailedTransactionMetadata)
    status = str(response.err()) if failed else None
    meta = response.meta() if failed else response
    observed = (status, vm.get_account(account), meta.fee(), meta.inner_instructions())
    return observed, meta.compute_units_consumed()


def calls(binary):
    return Counter(
        pc + 1 + imm for pc, (op, regs, _, imm)
        in enumerate(iter_unpack("<BBhi", binary[120:]))
        if op == 0x85 and regs == 0x10
    )


def frame_probe(gap, fail):
    """Three-trip loop, r0 and r1 live across it, all saved registers live out."""
    c = Assembler()
    c.reserve(gap)
    slot = c.reserve(8)
    c.const(0, 1001 + gap)
    c.mov(9, 1)
    for register in (6, 7, 8):
        c.const(register, 0)
    # A distinct code position as well as a different frame offset.
    padding = (gap // 8) % 30
    for _ in range(padding):
        c.alu("+", 0, 1)
    c.mark("loop")
    c.alu("+", 9, 1)  # Make the final spill slot observable after return.
    c.const(4, (1 << 32) + 5)
    c.store(FP, slot, 4)
    c.load(5, FP, slot)
    for register in (6, 7, 8):
        c.alu("+", register, register - 5)
    c.const(3, 0)
    for increment in range(130):
        c.alu("+", 3, increment)
    c.check("==", 3, sum(range(130)) + int(not fail), 1 << 32)
    c.repeat_bounds[len(c.insns)] = 2
    c.branch("<", 6, 3, "loop")
    c.alu("-", 9, 3)
    c.check("!=", 9, 1, 12, reg=True)
    c.check("!=", 0, 1001 + gap + padding, 13)
    for register in (6, 7, 8):
        c.check("!=", register, 3 * (register - 5), 8 + register)
    c.check("!=", 4, 5, 17, reg=True)
    c.load(2, FP, slot)
    c.check("!=", 2, 4, 18, reg=True)
    return c, c.link()[0]


class Outline(unittest.TestCase):
    def test_unhandled_control_transfer_keeps_bodies_private(self):
        # Signed branches, indirect calls and already-linked calls cannot be
        # relocated by this pass, even when a separate block looks shareable.
        for op, src, target in ((0xc5, 0, "out"), (0x8d, 0, 0), (0x85, 1, 0)):
            c = Assembler()
            c.emit(op, src=src, off=target)
            for index in range(130):
                c.alu("+", 3, index)
            c.mark("out")
            raw = c.link()[0]
            bodies = {0: raw, 1: raw}
            with self.subTest(op=op):
                self.assertEqual(share_regions({0: c, 1: c}, bodies), b"")
                self.assertEqual(bodies, {0: raw, 1: raw})

    def test_wide_shared_section(self):
        # Independent caller groups. Over 32k slots after sharing, but only
        # the relocated i32 calls leave the short-branch range.
        probes = []
        for group in range(2):
            for _ in range(2):
                c = Assembler()
                c.const(3, 0)
                for step in range(17000):
                    c.alu("+", 3, group * 20000 + step)
                c.check("!=", 3, group * 20000 * 17000 + sum(range(17000)), 31)
                c.const(0, 0)
                probes.append((c, c.link()[0]))
        bodies = {i: raw for i, (_, raw) in enumerate(probes)}
        tail = share_regions({i: c for i, (c, _) in enumerate(probes)}, bodies)
        self.assertGreater(len(tail) // 8, 32767)
        group = b"".join(bodies.values())
        self.assertLess(len(group) // 8, 1024)
        code = elf(group + tail)
        targets = calls(code)
        self.assertEqual(sum(targets.values()), 4)
        self.assertTrue(all(len(group) // 8 <= pc < (len(code) - 120) // 8 for pc in targets))
        if LiteSVM is not None:
            self.assertIsNone(run(code)[0][0])

    def test_edge_inside_region(self):
        # No 96-slot segment survives a split at the outside edge's destination.
        def make(target):
            c = Assembler()
            c.branch("==", 0, 0, "middle")
            for index in range(130):
                if index == target:
                    c.mark("middle")
                c.alu("+", 3, index)
            return c, c.link()[0]

        for targets in ((0, 65), (65, 0)):
            probes = [make(target) for target in targets]
            bodies = {i: body for i, (_, body) in enumerate(probes)}
            original = bodies.copy()
            self.assertEqual(share_regions({i: c for i, (c, _) in enumerate(probes)}, bodies), b"")
            self.assertEqual(bodies, original)

    def test_distinct_failure_codes(self):
        # Equal physical jump distances cannot hide different failure outcomes.
        def make(code):
            c = Assembler()
            for index in range(130):
                if index == 65:
                    c.check("==", 3, 17, code)
                c.alu("+", 3, index)
            return c, c.link()[0]

        probes = [make(code) for code in (1 << 32, 17)]
        bodies = {i: body for i, (_, body) in enumerate(probes)}
        original = bodies.copy()
        self.assertEqual(share_regions({i: c for i, (c, _) in enumerate(probes)}, bodies), b"")
        self.assertEqual(bodies, original)

    def test_independent_pairs(self):
        for _, source in ROUTES:
            self.assertIsNotNone(ir.encode_typed(source)[1].analysis.entry)
        # Each pair must independently benefit even without the other applications.
        for i, minimum in ((0, 2), (2, 1), (4, 2)):
            pair = ROUTES[i:i + 2]
            private = bundle(pair, share=False, errors=ERRORS)
            if i < 2:
                self.assertEqual(bundle(pair, errors=ERRORS), private)
            with self.assertRaises(ValueError):
                bundle(pair, errors=ERRORS, outline=True, share=False)
            shared = bundle(pair, errors=ERRORS, outline=True)
            with self.subTest(pair=i):
                self.assertLess(len(shared), len(private))
                self.assertGreaterEqual(sum(n >= 2 for n in calls(shared).values()), minimum)
                if i < 4:
                    self.assertFalse(calls(private))
                else:
                    # Both native callers use one copy of their nested functions.
                    self.assertLess(len(calls(shared)), len(calls(private)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_three_callers(self):
        third = (7, ROUTES[0][1].replace("before + units", "before + units + 1"))
        group = ROUTES[:2] + [third]
        for routes in (group, group[::-1]):
            private = bundle(routes, share=False, errors=ERRORS)
            shared = bundle(routes, outline=True, errors=ERRORS)
            self.assertLess(len(shared), len(private))
            self.assertTrue(any(count >= 3 for count in calls(shared).values()))
            for tag, _ in routes:
                for units in (0, 2, 41):
                    args = dict(tag=tag, arg=units, words=(10, 0, 2, 3, 4, 1, 50, 30))
                    self.assertEqual(run(private, **args)[0], run(shared, **args)[0])

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_dispatch(self):
        for routes in (ROUTES, list(reversed(ROUTES))):
            private = bundle(routes, share=False, errors=ERRORS)
            shared = bundle(routes, errors=ERRORS, outline=True)
            self.assertLess(len(shared), len(private))
            self.assertEqual(shared, bundle(routes, errors=ERRORS, outline=True))
            costs = []
            for tag, arg, initial, reason, result in cases():
                with self.subTest(first=routes[0][0], tag=tag, arg=arg, reason=reason):
                    old, before = run(private, tag=tag, arg=arg, words=initial)
                    now, after = run(shared, tag=tag, arg=arg, words=initial)
                    self.assertEqual(now, old)
                    if reason is None:
                        self.assertIsNone(now[0])
                    else:
                        self.assertIn(reason, now[0])
                    expected = Account(10**8, pack(f"<{len(result)}Q", *result),
                                       Pubkey.from_bytes(bytes([19]) * 32))
                    self.assertEqual(now[1], expected)
                    costs.append((before, after))
            self.assertEqual(len(costs), 30)
            before, after = map(sum, zip(*costs))
            peak = max(b - a for a, b in costs)
            print("outline", routes[0][0], len(private), len(shared), before, after, peak)
            # Local regression budgets include call overhead on repeated inner paths.
            self.assertLessEqual(peak, 80)
            self.assertLessEqual(after * 100, before * 107)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_relative_frames(self):
        for gaps in ((0, 64), (72, 8), (3992, 0), (0, 4000), (0, 4008), (0, 4088)):
            for fail in (False, True):
                probes = [frame_probe(gap, fail) for gap in gaps]
                code = {i: binary for i, (_, binary) in enumerate(probes)}
                tail = share_regions({i: c for i, (c, _) in enumerate(probes)}, code)
                # r0/r1 saves plus register slots through r9 require 88 extra bytes.
                self.assertEqual(bool(tail), max(gaps) + 8 + 88 <= 4096)
                for index, (_, raw) in enumerate(probes):
                    with self.subTest(gaps=gaps, fail=fail, index=index):
                        if not tail:
                            self.assertEqual(raw, code[index])
                        selector = Assembler()
                        if index:
                            selector.jump("second")
                            selector.labels["second"] = 1 + len(code[0]) // 8
                        binary = elf(selector.encode_linked()[0] + code[0] + code[1] + tail)
                        reference, _ = run(elf(raw))
                        actual, _ = run(binary)
                        self.assertEqual(reference, actual)
                        if fail:
                            self.assertIn("Custom(0)", actual[0])
                        else:
                            self.assertIsNone(actual[0])


def calibration(kind):
    # Compound a calibration factor five times, rounding toward zero at
    # every step. No duplicate handler, explicit native function or loop.
    rows = ["program calibrate", "checked integers", "input tag:u8 scale:u64",
            f"account sensor mut owned value:{kind} factor:{kind}"]
    prev = "sensor.value"
    for i in range(5):
        rows.append(f"let x{i}:{kind} = {prev} * sensor.factor / {kind}(scale)")
        prev = f"x{i}"
    return "\n".join([*rows, f"sensor.value = {prev}", "accept", ""])


class RepeatedRegions(unittest.TestCase):
    def test_account_for_return_and_saved_registers_before_sharing(self):
        from rb.outline import within_call_budget
        self.assertTrue(within_call_budget(48, bytes(10*8), {2: -8}))
        self.assertFalse(within_call_budget(48, bytes(11*8), {2: -8}))

        def body(width, registers, enabled):
            c = Assembler()
            c.typed_ranges = enabled
            c.sections = [("first", 0), ("second", width)]
            for _ in range(2):
                for i in range(width):
                    c.alu("+", 2 + i % registers, i + 1)
            raw = c.link()[0]
            code = {0: raw}
            tail = share_regions({0: c}, code, repeats=True)
            if not tail:
                self.assertEqual(code[0], raw)
            else:
                self.assertLess(len(code[0]) + len(tail), len(raw))
            return bool(tail)

        self.assertTrue(body(48, 6, False))
        self.assertFalse(body(48, 6, True))
        self.assertTrue(body(48, 1, True))
        self.assertTrue(body(192, 6, True))

    def test_similar_bodies_beyond_neighbor_search(self):
        with self.assertRaisesRegex(ValueError, "requires outlining"):
            bundle(ROUTES, match_by_content=True)
        for mismatch in (False, True):
            compiled, original = {}, {}
            for i in range(8):
                c = Assembler()
                c.const(3, -sum(range(75)) if i == 7 else 0)
                for j in range(150):
                    if j == 75:
                        c.check("==", 3, 0, 24 + int(i == 7 and mismatch))
                    c.alu("+", 3, j if i in (0, 7) else 1000*i + j)
                original[i] = c.link()[0]
                compiled[i] = c
            self.assertFalse(share_regions(compiled, original.copy()))
            linked = original.copy()
            tail = share_regions(compiled, linked, match_by_content=True)
            self.assertEqual(bool(tail), not mismatch)
            if mismatch:
                self.assertEqual(linked, original)
            elif LiteSVM is not None:
                image = b"".join(linked.values()) + tail
                for caller in (0, 7):
                    # A relative jump keeps the linked call displacements intact.
                    skip = sum(len(linked[i]) for i in range(caller)) // 8
                    entry = pack("<BBhi", 0x05, 0, skip, 0)
                    expected = run(elf(original[caller]))[0]
                    if caller == 7:
                        self.assertIn("Custom(24)", expected[0])
                    else:
                        self.assertIsNone(expected[0])
                    self.assertEqual(expected, run(elf(entry + image))[0])

    def test_private_incompatible_windows(self):
        # Only the two marked 48-slot windows are eligible. Both addresses
        # must move by the same amount, even within the same handler.
        for case in ("match", "different error", "stack shape", "incoming edge", "no spill"):
            c = Assembler()
            c.sections = []
            c.reserve(4096 if case == "no spill" else 32)
            c.const(3, 1)
            if case == "incoming edge":
                c.branch("==", 3, 0, "inside")
            for copy in (0, 1):
                c.sections.append(("calculation", len(c.insns)))
                slot = -8 - copy * 16
                c.store(FP, slot, 3)
                c.load(3, FP, slot - (8 if copy and case == "stack shape" else 0))
                for i in range(45):
                    if copy and i == 20:
                        c.mark("inside")
                    c.alu("+", 3, i)
                c.check("==", 3, 0, 24 + int(copy and case == "different error"))
            raw = c.link()[0]
            code = {0: raw}
            tail = share_regions({0: c}, code, repeats=True)
            with self.subTest(case=case):
                self.assertEqual(bool(tail), case == "match")
                if not tail:
                    self.assertEqual(code[0], raw)
                elif LiteSVM is not None:
                    self.assertEqual(run(elf(raw))[0], run(elf(code[0] + tail))[0])

    def test_explicit_policy(self):
        routes = [(1, calibration("u128"))]
        for options in (dict(repeats=True), dict(outline=True, repeats=1)):
            with self.assertRaisesRegex(ValueError, "require outlining"):
                bundle(routes, **options)
        self.assertEqual(bundle(routes), bundle(routes, outline=True))
        self.assertEqual(bundle(ROUTES, outline=True), bundle(ROUTES, outline=True, repeats=False))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_compound_calibration(self):
        for kind in ("i128", "u128"):
            signed = kind == "i128"
            low, high = (-(1 << 127), 1 << 127) if signed else (0, 1 << 128)
            routes = [(1, calibration(kind))]
            private = bundle(routes, outline=True)
            shared = bundle(routes, outline=True, repeats=True)
            self.assertLess(len(shared) * 100, len(private) * 80)
            self.assertEqual(shared, bundle(routes, outline=True, repeats=True))
            self.assertGreaterEqual(max(calls(shared).values()), 3)
            cases = [(0, 0, 1), (5, 3, 0), (high - 1, 1, 1), (high - 1, 2, 1),
                     (high // 16, 2, 1), (2**80 + 17, 47, 13), (97, 2**65 + 3, 2**63)]
            if signed:
                cases += [(low, 1, 1), (low, -1, 1), (-117, -5, 3), (-2**80, 7, 13)]
            for initial, factor, scale in cases:
                with self.subTest(kind=kind, initial=initial, factor=factor, scale=scale):
                    expected = initial
                    error = False
                    for _ in range(5):
                        product = expected * factor
                        if not low <= product < high or not scale:
                            error, expected = True, initial
                            break
                        expected = (abs(product) // scale) * (-1 if product < 0 else 1)

                    def encoded(value):
                        return value.to_bytes(16, "little", signed=signed)

                    words = [n for value in (initial, factor) for n in (value % 2**64, value >> 64 & (2**64 - 1))]
                    args = dict(tag=1, arg=scale, words=words)
                    before, _ = run(private, **args)
                    after, _ = run(shared, **args)
                    self.assertEqual(before, after)
                    self.assertEqual(after[0] is not None, error)
                    self.assertEqual(after[1].data, encoded(expected) + encoded(factor))


if __name__ == "__main__":
    unittest.main()
