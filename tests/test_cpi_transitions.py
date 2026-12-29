"""Two narrow post-CPI contracts. Tests use no live keys or external RPC."""
from importlib.util import find_spec
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.language import SPL, SPL22


ALLOCATE = f"""program allocate
checked integers
input funds:u64
account payer signer mut
account mint signer mut
callee system "11111111111111111111111111111111"
callee spl "{SPL22}"
invoke(system,[write_sign(payer),write_sign(mint)],[u8(0),u8(0),u8(0),u8(0),u64(funds),u64(170),pubkey(spl.key)])
invoke(spl,[write(mint)],[u8(32)])
invoke(spl,[write(mint)],[u8(20),u8(2),pubkey(payer.key),u8(1),pubkey(payer.key)])
accept
"""
RETIRE = f"""program retire
checked integers
input amount:u64
account vault mut token
account destination mut token
account receiver mut signer
account state mut owned version:u8
callee spl "{SPL}"
pda state = ["state", receiver.key]
require destination.authority == receiver.key
require vault.authority == state.key
invoke(spl,[write(vault),write(destination),sign(state)],[u8(3),u64(amount)])
invoke(spl,[write(vault),write(receiver),sign(state)],[u8(9)])
close_pda(state,receiver)
accept
"""

class Boundaries(unittest.TestCase):
    def test_allow_only_proven_setup_and_close_roles(self):
        for optimized in (False, True):
            for source, changes in (
                (ALLOCATE, [
                    ("u64(170)", "u64(0)"),
                    ("u64(170)", "u64(funds)"),
                    ("u64(170)", "u64(10241)"),
                    ("pubkey(spl.key)", "pubkey(payer.key)"),
                    ("write(mint)", "write(payer)"),
                    ("write_sign(mint)", "write(mint)"),
                    ("u8(32)", "u8(9)"),
                    ("u8(32)", "u8(32),u8(0)"),
                    (SPL22, SPL),
                ]),
                (RETIRE, [
                    ("close_pda(state,receiver)", "close_pda(state,destination)"),
                    ("sign(state)],[u8(9)]", "sign(receiver)],[u8(9)]"),
                    ("u8(9)", "u8(9),u8(0)"),
                    ("close_pda(state,receiver)", "close(state,receiver)"),
                    ("accept", "require amount == 1\naccept"),
                    (SPL, SPL22),
                ]),
            ):
                compile_program(ir.encode(source), optimize=optimized, compact_cpi=True)
                for old, new in changes:
                    self.assertIn(old, source)
                    with self.subTest(old=old, new=new, optimized=optimized), self.assertRaises(ValueError):
                        compile_program(ir.encode(source.replace(old, new)),
                                        optimize=optimized, compact_cpi=True)

    def test_group_pointer_setup_requires_exact_layout(self):
        group = ALLOCATE.replace("u8(32)", "u8(40),u8(0),pubkey(payer.key),pubkey(mint.key)")
        compile_program(ir.encode(group))
        with self.assertRaises(ValueError):
            compile_program(ir.encode(group.replace("u8(40),u8(0)", "u8(40),u8(1)")))


@unittest.skipUnless(find_spec("solders"), "LiteSVM required")
class Transitions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scale.foundation import token22 as t
        cls.t = t
        cls.pid = t.Pubkey.from_bytes(bytes([99])*32)

    def create(self, source, flags, signed, repeated):
        t, pid = self.t, self.pid
        image = compile_program(ir.encode(source), **flags)[0]
        vm = t.bank(pid, image)
        rent = vm.minimum_balance_for_rent_exemption(170)
        roles = [t.AccountMeta(t.WALLET, True, True), t.AccountMeta(t.MINT, signed, True),
                 t.readonly(t.SYSTEM), t.readonly(t.TOKEN)]
        calls = [t.Instruction(pid, t.pack("<Q", rent), roles)]
        after = {t.WALLET: vm.get_account(t.WALLET), t.MINT: None}
        error = 3 if not signed else 6 if repeated else None
        if error is None:
            after = {t.WALLET: t.Account(10**8 - rent, b"", t.SYSTEM),
                     t.MINT: t.Account(rent, t.extension_data(4, 2, vm.get_clock(), True), t.TOKEN)}
        row = t.execute(vm, calls, [t.FEE, t.OWNER] + ([t.NEW] if signed else []), after, error)
        self.assertEqual(row["cpis"], 0 if not signed else 4 if repeated else 3)
        if signed:
            payload = t.pack("<IQQ", 0, rent, 170) + bytes(t.TOKEN)
            self.assertEqual(row["trace"][0][0],
                             (2, str(t.SYSTEM), [str(t.WALLET), str(t.MINT)], payload.hex()))
        return row

    def retire(self, flags, denied, partial):
        t, pid = self.t, self.pid
        spl = t.Pubkey.from_string(SPL)
        image = compile_program(ir.encode(RETIRE), **flags)[0]
        vm = t.bank(pid, image)
        state, _ = t.Pubkey.find_program_address([b"state", bytes(t.WALLET)], pid)
        vault, dst, other = [t.Pubkey.from_bytes(bytes([x])*32) for x in (105, 106, 107)]

        def token(owner, n, close=None):
            data = t.TokenAccount(t.MINT, owner, n, None, t.TokenAccountState.Initialized, None, 0, close)
            return t.Account(3_000_000, bytes(data), spl)

        before = {vault: token(state, 57, other if denied else None), dst: token(t.WALLET, 8),
                  state: t.Account(1_200_000, b"x", pid), t.WALLET: vm.get_account(t.WALLET)}
        for key, account in before.items():
            vm.set_account(key, account)
        roles = [t.AccountMeta(vault, False, True), t.AccountMeta(dst, False, True),
                 t.AccountMeta(t.WALLET, True, True), t.AccountMeta(state, False, True), t.readonly(spl)]
        calls = [t.Instruction(pid, t.pack("<Q", 56 if partial else 57), roles)]
        after = before if denied or partial else {
            vault: None, dst: token(t.WALLET, 65), state: None,
            t.WALLET: t.Account(104_200_000, b"", t.SYSTEM)}
        error = 13 if partial else 4 if denied else None
        row = t.execute(vm, calls, [t.FEE, t.OWNER], after, error)
        self.assertEqual(row["cpis"], 1 if partial else 2)
        if not partial:
            self.assertEqual(row["trace"][0][1], (2, str(spl), list(map(str, (vault, t.WALLET, state))), "09"))
        return row

    def compare(self, run):
        reference = run(dict(optimize=False))
        reference.pop("cu")
        for flags in ({}, dict(compact_cpi=True, register_alloc=True, typed_ranges=True)):
            current = run(flags)
            current.pop("cu")
            self.assertEqual(reference, current)

    def test_allocation_signature_and_late_failure(self):
        for signed, repeated in ((True, False), (False, False), (True, True)):
            # A second InitializeMint2 fails after System creation and successful setup.
            source = ALLOCATE.replace("accept", ALLOCATE.splitlines()[-2] + "\naccept") if repeated else ALLOCATE
            with self.subTest(signed=signed, repeated=repeated):
                self.compare(lambda flags: self.create(source, flags, signed, repeated))

    def test_empty_balance_and_close_authority(self):
        for denied, partial in ((False, False), (True, False), (False, True)):
            with self.subTest(denied=denied, partial=partial):
                self.compare(lambda flags: self.retire(flags, denied, partial))
