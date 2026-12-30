"""Checked scalar allocation must preserve every observable effect."""
from importlib.util import find_spec
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.registers import cleanup_scalar_registers, forward_private_words, input_accesses
from rb.sbpf import Assembler, FP, LOAD, STORE
from test_compact_families import LiteSVM, execute, SENSOR, wire
from test_register_vm import RELOCATE, SETTLE, settle

OPTIONS = dict(compact_math=True, register_alloc=True, typed_ranges=True)
MAX = (1 << 64) - 1

# Unrelated to the historical financial dispatcher. First write can happen
# before the checked second addition; overflow must roll it back.
LEDGER = """program delivery
checked integers
input weight:u64 quantity:u64 divisor:u64
account state mut owned latest:u64 shipped:u64
require weight <= 1000000 else 6010
require quantity <= 1000000 else 6011
require divisor > 0 else 6012
let portion:u64 = (weight*quantity)/divisor
state.latest = portion
state.shipped = state.shipped+portion
accept
"""

def machine():
    c = Assembler()
    c.reserve(16)
    c.sections, c.write_sections = [], []
    c.verify_all = False
    return c


def replay_words(image, initial, args, *, writable=True, wrong_owner=False):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    payer = Keypair.from_seed(bytes([31])*32)
    pid, state = (Pubkey.from_bytes(bytes([b])*32) for b in (32, 33))
    owner = Pubkey.default() if wrong_owner else pid
    vm = LiteSVM()
    vm.add_program(pid, image)
    vm.airdrop(payer.pubkey(), 10**9)
    initial_account = Account(10**8, pack("<2Q", *initial), owner)
    vm.set_account(state, initial_account)
    ix = Instruction(pid, pack("<"+"Q"*len(args), *args), [AccountMeta(state, False, writable)])
    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
    r = vm.send_transaction(tx)
    failed = isinstance(r, FailedTransactionMetadata)
    meta = r.meta() if failed else r
    account = vm.get_account(state)
    assert account.owner == owner and account.lamports == initial_account.lamports
    assert not any(meta.inner_instructions()) and not meta.return_data().data
    assert vm.get_balance(payer.pubkey()) == 10**9 - meta.fee()
    if failed:
        assert account == initial_account
    return (str(r.err()) if failed else None, account, meta.fee(), bytes(tx)), meta.compute_units_consumed()


class ScalarCleanup(unittest.TestCase):
    def test_policy(self):
        b = ir.encode(LEDGER)
        for opts in ({}, dict(register_alloc=True), dict(typed_ranges=True)):
            with self.assertRaisesRegex(ValueError, "scalar cleanup"):
                compile_program(b, **opts, scalar_cleanup=True)
        with self.assertRaisesRegex(ValueError, "scalar cleanup"):
            compile_program(b, **OPTIONS, scalar_cleanup=1)
        with self.assertRaisesRegex(ValueError, "scalar cleanup"):
            bundle([(1, LEDGER)], **OPTIONS, outline=True, scalar_cleanup=True)
        self.assertEqual(compile_program(b, **OPTIONS), compile_program(b, **OPTIONS, scalar_cleanup=False))

    def test_literal_and_copy_cleanup(self):
        c = machine()
        c.const(2, 13)
        c.const(2, 13)
        c.const(3, 0x0123456789abcdef)
        c.mov(4, 2)
        c.mov(4, 2)
        c.check("!=", 4, 13, 31)
        # Use the retained literal only on the successful path.
        c.const(0, 0)
        cleanup_scalar_registers(c)
        self.assertEqual([i[0] for i in c.insns], [0xb7, 0xbf, 0x55])

    def test_wide_literal_sign_extension_is_not_unsigned(self):
        c = machine()
        c.const(2, -1)
        c.const(2, 0xffffffff)
        c.const(3, 0xffffffff)
        c.check("!=", 2, 3, 32, reg=True)
        # Both equal positive wide literals need not reference the old -1.
        cleanup_scalar_registers(c)
        self.assertEqual([i[0] for i in c.insns], [0x18, 0, 0x18, 0, 0x5d])

    def test_external_store_disjoint_from_private_word(self):
        c = machine()
        c.mov(6, 1)
        c.const(2, 17)
        c.store(FP, -8, 2)
        c.store(6, 96, 2)
        c.load(3, FP, -8)
        c.const(4, 3)
        c.alu("+", 4, 3, reg=True)
        c.check("!=", 4, 20, 30)
        self.assertIn(3, input_accesses(c)[1])
        forward_private_words(c)
        self.assertEqual([i[0] for i in c.insns], [0xbf, 0xb7, 0x7b, 0xb7, 0x0f, 0x55])
        self.assertEqual(c.insns[-2][2], 2)

    def test_no_forwarding_across_ambiguous_or_protected_operations(self):
        for reason in ("alias", "partial", "clobber", "late_clobber", "join", "call", "protected", "pointer", "loop"):
            with self.subTest(reason=reason):
                c = machine()
                c.const(2, 17)
                if reason == "join":
                    c.branch("==", 1, 0, "join")
                c.store(FP, -8, 2)
                if reason == "alias":
                    c.pointer(6, FP, -8)
                    c.store(6, 0, 4)
                if reason == "partial":
                    c.store(FP, -7, 4, 1)
                if reason == "clobber":
                    c.const(2, 25)
                if reason == "join":
                    c.mark("join")
                if reason == "call":
                    c.emit(0x85)
                if reason == "protected":
                    c.sections = [("begin", 0), ("end", 0)]
                if reason == "loop":
                    c.mark("loop")
                c.load(3, FP, -8)
                if reason == "late_clobber":
                    c.const(2, 25)
                if reason == "pointer":
                    c.load(4, 3)
                    c.check("!=", 4, 0, 38)
                else:
                    c.const(4, 3)
                    c.alu("+", 4, 3, reg=True)
                    c.check("!=", 4, 20, 38)
                if reason == "protected":
                    c.sections[-1] = ("end", len(c.insns))
                    c.write_sections = [(0, 1)]
                if reason == "loop":
                    c.repeat_bounds[len(c.insns)] = 2
                    c.branch("!=", 4, 0, "loop")
                before = list(c.insns)
                forward_private_words(c)
                self.assertEqual(c.insns, before)

    def test_preserve_linked_interval_and_unknown_control(self):
        c = machine()
        c.const(2, 17)
        c.sections = [("begin", 0), ("end", 1)]
        c.write_sections = [(0, 1)]
        cleanup_scalar_registers(c)
        self.assertEqual(len(c.insns), 1)
        c.emit(0x8d)
        before = list(c.insns)
        cleanup_scalar_registers(c)
        self.assertEqual(c.insns, before)

    @unittest.skipUnless(find_spec("z3"), "Z3 required")
    def test_machine_rule_64_bit(self):
        # Byte-addressed proof: VM regions differ and the offsets cannot
        # wrap their 32-bit region. A full private spill remains unchanged
        # across every supported width of an input-region store.
        import z3
        x, other = z3.BitVecs("x other", 64)
        frame_offset, input_offset = z3.BitVecs("frame_offset input_offset", 32)
        frame = z3.Concat(z3.BitVecVal(2,32), frame_offset)
        address = z3.Concat(z3.BitVecVal(4,32), input_offset)
        memory = z3.Array("mem", z3.BitVecSort(64), z3.BitVecSort(8))
        def write(m, ptr, value, width):
            for i in range(width):
                m = z3.Store(m,ptr+i,z3.Extract(8*i+7,8*i,value))
            return m
        def load(m, ptr):
            return z3.Concat(*[z3.Select(m,ptr+i) for i in reversed(range(8))])
        original=write(memory,frame,x,8)
        for width in (1,2,4,8):
            loaded=load(write(original,address,other,width),frame)
            solver=z3.Solver()
            solver.add(z3.ULE(frame_offset,0xfffffff8),z3.ULE(input_offset,0xfffffff8))
            solver.add(z3.Or(loaded!=x,
                             z3.ULT(loaded+other,loaded)!=z3.ULT(x+other,x)))
            self.assertEqual(solver.check(),z3.unsat)
        # Negative control: an overlapping byte write can change the word.
        solver=z3.Solver()
        solver.add(load(write(original,frame+7,other,1),frame)!=x)
        self.assertEqual(solver.check(),z3.sat)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_independent_state_oracle(self):
        images = [compile_program(ir.encode(LEDGER), **OPTIONS, scalar_cleanup=flag)[0] for flag in (False, True)]
        self.assertLess(len(images[1]), len(images[0]))
        rng = Random(61128)
        for i in range(96):
            x, y, d = (rng.randrange(1000001), rng.randrange(1000001), rng.randrange(1,1000001))
            initial = (rng.getrandbits(64), rng.getrandbits(64))
            if i%6 == 1: x = 1000001
            if i%6 == 2: y = 1000001
            if i%6 == 3: d = 0
            if i%6 == 4: x,y,d,initial = 2,1,1,(7,MAX)
            expected = initial
            error = (6010 if x > 1000000 else 6011 if y > 1000000 else 6012 if not d else None)
            if error is None:
                value = x*y//d
                if initial[1]+value > MAX: error=11
                else: expected=(value,initial[1]+value)
            a,b = [replay_words(im,initial,(x,y,d)) for im in images]
            self.assertEqual(a[0], b[0])
            self.assertLessEqual(b[1],a[1])
            self.assertEqual(b[0][1].data, pack("<2Q",*expected))
            if error is None:self.assertIsNone(b[0][0])
            else:self.assertIn(f"Custom({error})",b[0][0])
        for args, writable, wrong_owner, code in [((1,2,0),False,False,4), ((1,2,0),True,True,9), ((1,2),True,False,8)]:
            a,b = [replay_words(im,(5,7),args,writable=writable,wrong_owner=wrong_owner) for im in images]
            self.assertEqual(a[0],b[0])
            self.assertIn(f"Custom({code})",b[0][0])

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_cpi_and_runtime_record_boundaries(self):
        images = [compile_program(ir.encode(SETTLE), **OPTIONS, scalar_cleanup=f)[0] for f in (False, True)]
        for args in [(2,5,30),(2,5,3),(MAX,2,MAX),(1,5,20)]:
            a,b = [settle(im,pack("<3Q",*args)) for im in images]
            self.assertEqual(a[0],b[0]); self.assertLessEqual(b[1],a[1])
        images = [compile_program(ir.encode(RELOCATE), **OPTIONS, scalar_cleanup=f)[0] for f in (False, True)]
        for count,src,dst,units,fee in [(2,0,1,10,1),(3,1,2,100,3),(9,0,1,10,1),
                                        (2,4,1,10,1),(2,0,1,MAX,2)]:
            left,right = [execute(im,pack("<BBBQQ",count,src,dst,units,fee),pack("<4Q",100,200,300,5)) for im in images]
            self.assertEqual(left[0],right[0]);self.assertLessEqual(right[1],left[1])

    @unittest.skipUnless(find_spec("z3") and LiteSVM is not None, "Z3 and LiteSVM required")
    def test_recheck_exact_linked_write(self):
        from rb.checks.check_bundle import check_bundle
        routes = [(7,SENSOR)]
        opts=dict(**wire(SENSOR),**OPTIONS,scalar_cleanup=True)
        image=bundle(routes,**opts)
        result=check_bundle(routes,image,**opts)
        self.assertEqual(len(result["handlers"][0]["sites"]),1)
        base=bundle(routes,**{**opts,"scalar_cleanup":False})
        for count in range(1,9):
            vals=list(range(1,count+1))
            message=pack(f"<BB{count}H",7,count,*vals)
            a,b=[execute(i,message,bytes(16)) for i in (base,image)]
            self.assertEqual(a[0],b[0]);self.assertLessEqual(b[1],a[1])
