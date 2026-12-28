"""Compare checked call chains on signed transactions with identical wire bytes."""
from importlib.util import find_spec
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rb import cpi_frame, ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.language import SPL22
from rb.sbpf import FP, LOAD, STORE


PAYMENTS = """program settle
checked integers
input first:u64 second:u64
account payer signer mut
account recipient mut
callee system "11111111111111111111111111111111"
invoke(system,[write_sign(payer),write(recipient)],[u8(2),u8(0),u8(0),u8(0),u64(first)])
invoke(system,[write_sign(payer),write(recipient)],[u8(2),u8(0),u8(0),u8(0),u64(second)])
accept
"""


class FrameRules(unittest.TestCase):
    def test_explicit_policy(self):
        blob = ir.encode(PAYMENTS)
        with self.assertRaises(ValueError):
            compile_program(blob, compact_cpi=1)
        with self.assertRaises(ValueError):
            bundle([], compact_cpi="yes")
        self.assertEqual(compile_program(blob), compile_program(blob, compact_cpi=False))
        self.assertEqual(compile_program(blob, False), compile_program(blob, False, compact_cpi=True))

    def test_stack_store_and_changed_layout_break_reuse(self):
        target = SimpleNamespace(name="callee")
        a, b = SimpleNamespace(name="a"), SimpleNamespace(name="b")
        args = [(a, True, True), (b, True, False)]
        layout = cpi_frame.signature(target, args, -40, -72, -184)
        c = SimpleNamespace(payment_pending=True, body_index=2, in_data=-8, insns=[],
                            _cpi_frame=(1, layout, 0))
        self.assertTrue(cpi_frame.adjacent(c, layout))
        for other in (cpi_frame.signature(target, args[::-1], -40, -72, -184),
                      cpi_frame.signature(target, [(a, True, False), args[1]], -40, -72, -184),
                      cpi_frame.signature(target, args, -48, -80, -192),
                      cpi_frame.signature(b, args, -40, -72, -184)):
            self.assertFalse(cpi_frame.adjacent(c, other))
        c.insns = [(LOAD[8], 0, FP, -8, 0, "reload")]
        self.assertTrue(cpi_frame.adjacent(c, layout))
        c.insns = [(STORE[8], FP, 2, -72, 0, "overwrite")]
        self.assertFalse(cpi_frame.adjacent(c, layout))
        c.insns = []
        c.body_index += 1
        self.assertFalse(cpi_frame.adjacent(c, layout))

    def test_different_accounts_and_unrecognized_chain(self):
        changed = PAYMENTS.replace("account recipient mut", "account recipient mut\naccount other mut")
        changed = changed.replace("write(recipient)", "write(other)", 1)
        blob = ir.encode(changed)
        self.assertEqual(compile_program(blob), compile_program(blob, compact_cpi=True))
        unsupported = PAYMENTS.replace("11111111111111111111111111111111", SPL22)
        for flag in (True, False):
            with self.assertRaisesRegex(ValueError, "unsupported CPI sequence"):
                compile_program(ir.encode(unsupported), compact_cpi=flag)


@unittest.skipUnless(find_spec("solders"), "LiteSVM required")
class CompactExecutions(unittest.TestCase):
    def compare(self, old, new):
        original, candidate = old.pop("cu"), new.pop("cu")
        self.assertEqual(old, new)
        self.assertLessEqual(candidate, original)
        return original - candidate

    def test_same_accounts_two_system_transfers_and_second_failure(self):
        from scale.foundation import token22 as t
        pid = t.Pubkey.from_bytes(bytes([99]) * 32)
        images = [compile_program(ir.encode(PAYMENTS), compact_cpi=v)[0] for v in (False, True)]
        self.assertLess(len(images[1]), len(images[0]))
        for signed, amount, error in ((True, 4, None), (True, 10**8, 1), (False, 1, 3)):
            receipts = []
            for image in images:
                vm = t.bank(pid, image)
                vm.set_account(t.MINT, t.Account(10**6, b"", t.SYSTEM))
                ix = t.Instruction(pid, t.pack("<QQ", 3, amount), [t.AccountMeta(t.WALLET, signed, True),
                                   t.AccountMeta(t.MINT, False, True), t.readonly(t.SYSTEM)])
                paid = amount + 3 if error is None else 0
                state = {t.WALLET: t.Account(10**8 - paid, b"", t.SYSTEM),
                         t.MINT: t.Account(10**6 + paid, b"", t.SYSTEM)}
                receipt = t.execute(vm, [ix], [t.FEE] + ([t.OWNER] if signed else []), state, error)
                self.assertEqual(receipt["cpis"], 2 if signed else 0)
                receipts.append(receipt)
            self.assertEqual(self.compare(*receipts) > 0, signed)

    def test_same_signed_mint_paths_and_late_rollback(self):
        totals = [0, 0, 0, 0]
        for before, after, old, new in mint_replay():
            self.assertLess(after, before)
            delta = self.compare(old, new)
            if old["error"] is None:
                self.assertGreater(delta, 0)
            totals[0 if old["error"] is None else 1] += 1
            totals[2 if delta > 0 else 3] += 1
        self.assertEqual(totals[:2], [36, 54])
        self.assertGreater(totals[2], 36)


def mint_replay(*, scan=False):
    """Run the Foundation mint inputs on two Rootbit builds, without peer binaries."""
    from scale.foundation import token22 as t
    for framework, selectors in t.ENABLED.items():
        group = "anchor" if framework == "anchor" else "core"
        address = next(address for path, address in t.TARGETS[group].items()
                       if path.startswith("extensions/" + framework + "/"))
        pid = t.Pubkey.from_string(address)
        images = []
        # Isolate one change per comparison. The second trial holds
        # compact CPI frames fixed and varies only the account scanner.
        for candidate in (False, True):
            with patch.dict(t.OPTIONS, compact_cpi=scan or candidate,
                            compact_scan=scan and candidate):
                images.append(t.build("extensions", chained=True, prefund=group == "anchor"))
        for tag in selectors:
            cases = ["success", "unsigned", "occupied", "rollback"]
            if group == "core":
                cases.append("six")
            elif t.NAMES[tag] in t.PREFUND:
                cases.extend(("short", "exact", "nonempty"))
            for case in cases:
                old, new = [t.mint_trial(pid, image, framework, tag, case, "chained") for image in images]
                yield len(images[0]), len(images[1]), old, new


def report(scan):
    from collections import Counter
    sizes, totals = set(), Counter()
    for before, after, old, new in mint_replay(scan=scan):
        sizes.add((before, after))
        group = "success" if old["error"] is None else "rejected"
        orig, cand = old.pop("cu"), new.pop("cu")
        if old != new or cand > orig or after >= before:
            raise ValueError("CPI profile regression")
        totals[group + "_before"] += orig
        totals[group + "_after"] += cand
        totals["lower" if cand < orig else "equal"] += 1
    if totals["lower"] + totals["equal"] != 90:
        raise ValueError("incomplete CPI profile")
    print("scan" if scan else "CPI", "ELF pairs", sorted(sizes), "CU", dict(totals))


if __name__ == "__main__":
    report(False)
    report(True)
