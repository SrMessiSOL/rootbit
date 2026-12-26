"""Source-level v4 regression matrix. No names are recognized by lowering."""

from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import compile_program
from rb.composition import Composed
from rb.semantics import analyze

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


SCALE = Path(__file__).resolve().parents[1] / "scale"
MIXED = (
    "asks_native asks_royalty asks_royalty_sol cancel dlmm_fees exchange exchange_interface "
    "execute indexed init_rate init_timelock liquidity propose rate_limit settle_swap timelock withdraw"
).split()


def source(name):
    text = (SCALE / (name + ".root")).read_text()
    for inc in ("pool_state.inc", "pool_guards.inc"):
        text = text.replace("# include " + inc, (SCALE / inc).read_text().rstrip())
    return text


def run(binary, data, *initial):
    vm = LiteSVM()
    program = Pubkey.new_unique()
    vm.add_program(program, binary)
    payer = Keypair.from_seed(bytes([27]) * 32)
    vm.airdrop(payer.pubkey(), 10**9)
    keys = [Keypair.from_seed(bytes([n+1])*32) for n in range(len(initial))]
    for key, raw in zip(keys, initial):
        vm.set_account(key.pubkey(), Account(10**8, raw, program))
    ix = Instruction(program, data, [AccountMeta(k.pubkey(), True, True) for k in keys])
    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer, *keys], vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    assert vm.get_account(payer.pubkey()).lamports == 10**9 - meta.fee()
    after = [vm.get_account(k.pubkey()) for k in keys]
    assert all(a.owner == program and a.lamports == 10**8 for a in after)
    return (str(result.err()) if failed else None), tuple(bytes(a.data) for a in after), meta.fee()


def words(*values):
    return struct.pack("<" + "Q"*len(values), *values)


class TypedEntries(unittest.TestCase):
    def test_separation(self):
        with (patch("rb.blocks.expand", side_effect=AssertionError),
              patch.object(Composed, "expr", side_effect=AssertionError),
              patch.object(Composed, "statement", side_effect=AssertionError)):
            for name in MIXED:
                with self.subTest(name=name):
                    text = source(name)
                    with patch.object(Composed, "declare", side_effect=AssertionError):
                        analysis = analyze(text)
                    self.assertTrue(analysis.entry)
                    blob, model = ir.encode_typed(text)
                    self.assertFalse(model.expanded_lines)
                    self.assertFalse(model.analysis.fallback)
                    self.assertEqual([s.op for s in analysis.entry.statements],
                                     [s.op for s in model.analysis.entry.statements])
                    self.assertTrue(compile_program(blob)[0])

    def test_effects(self):
        self.assertEqual(analyze(source("indexed")).entry.writes, ("state.entries",))
        model = analyze(source("execute"))
        self.assertEqual([(s.op, s.target) for s in model.entry.statements
                          if s.op in ("move_lamports", "close_pda")],
                         [("move_lamports", "vault"), ("close_pda", "proposal")])
        self.assertEqual(model.entry.writes, ("vault", "dest", "vault.delay", "proposal", "admin"))
        model = analyze(source("exchange_interface"))
        self.assertEqual(model.invocations[0].metas[-2:],
                         (("owner", False, "authority"), ("members", False, "signers")))
        self.assertEqual(model.invocations[1].metas[-1], ("vault", False, "pda"))
        self.assertEqual(model.roles[-1].capacity, 11)
        self.assertEqual(model.roles[0].binding, "old")
        native = analyze(source("asks_native"))
        self.assertEqual(native.roles[3].binding, "maker")
        self.assertEqual(native.roles[3].writable, False)
        self.assertEqual(native.roles[7].layout, "pinned")

    def test_bad_roles_and_lifetimes(self):
        for name, before, after in (
            ("execute", "account clock clockvar", "account clock clockvar mut"),
            ("execute", "account dest mut", "account dest"),
            ("execute", "move_lamports(vault, dest", "move_lamports(vault, vault"),
            ("execute", "move_lamports(vault, dest, proposal.amount)", "move_lamports(vault, dest, op)"),
            ("execute", "proposal mut owned", "proposal mut"),
            ("execute", "close_pda(", "close("),
            ("execute", "pda proposal = [", 'pda proposal = [program_id("11111111111111111111111111111111"),'),
            ("init_timelock", "admin signer mut", "admin mut"),
            ("init_timelock", "create_pda(admin", "vault.kind = 0\ncreate_pda(admin"),
            ("init_timelock", "create_pda(admin, vault, system, rent)", ""),
            ("init_timelock", "account rent rentvar", "account rent"),
            ("init_timelock", "create_pda(admin", "if id == 1\ncreate_pda(admin"),
            ("init_rate", "bump_of(vault)", "bump_of(custody)"),
            ("init_rate", "read(system)", "write(system)"),
            ("asks_native", "alias maker", "alias missing"),
            ("asks_native", "write(maker)", "write(receive)"),
            ("exchange", "account escrow mut token2022", "account escrow token2022"),
            ("exchange_interface", "token_any old", "token_any owner"),
            ("exchange_interface", "remaining signers 11", "remaining signers 17"),
            ("exchange_interface", "signers(members)", "read_all(members)"),
            ("exchange_interface", "authority(owner),signers(members)", "authority(owner)"),
            ("asks_royalty", "creator readonly royalty token_write", "creator readonly royalty readonly"),
            ("asks_royalty", "let valid", "let leaked:u64 = creator.lamports\nlet valid"),
            ("asks_royalty", "let side", "var side"),
            ("asks_royalty", "let side", "let side:u64 = 0\nlet side"),
            ("indexed", "amount:u64", "amount:u8"),
            ("indexed", "endwith", "endwith\ne.count = 1"),
            ("indexed", "e.deposit(amount)", "with mut state.entries[i] as x\nendwith"),
            ("indexed", "e.deposit(amount)", "e.deposit(index)"),
            ("indexed", "as e", "as amount"),
            ("timelock", "state signer mut owned", "state signer owned"),
            ("timelock", "state.vault.record()", "state.vault.record(qty)"),
            ("rate_limit", "credit:Credit", "credit:Bucket"),
        ):
            with self.subTest(name=name, before=before, after=after):
                src = source(name)
                self.assertIn(before, src)
                with self.assertRaises(ValueError):
                    analyze(src.replace(before, after))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_record_methods_by_value(self):
        # First store mutates the field used as the second store's argument.
        # Check split, strided byte and contiguous word layouts. A late
        # error must roll back both writes.
        for kind, fmt, n in (("u8", "B", 2), ("u8", "B", 6), ("u64", "Q", 6)):
            src = f"""program cache
checked integers
struct Cell tag:{kind} current:u64 previous:u64
fn Cell.rotate(mut self, old:u64)
    self.current = self.current + 1
    self.previous = old
    require old < 20 else 44
endfn
input idx:u64
account book mut owned rows:Cell[{n}]
with mut book.rows[idx] as cell
    cell.rotate(cell.current)
endwith
accept
"""
            binary = compile_program(ir.encode(src))[0]
            for idx in (0, n-1, n):
                with self.subTest(kind=kind, n=n, idx=idx):
                    pack = struct.Struct("<" + fmt + "QQ").pack
                    initial = pack(1, 19, 8) + pack(2, 20, 7) * (n-1)
                    status, (after,), _ = run(binary, words(idx), initial)
                    if idx == 0:
                        self.assertIsNone(status)
                        self.assertEqual(after, pack(1, 20, 19) + pack(2, 20, 7) * (n-1))
                    else:
                        self.assertIsNotNone(status)
                        if idx < n:
                            self.assertIn("Custom(44)", status)
                        self.assertEqual(after, initial)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_legacy_opt_in(self):
        # Inputs and account layouts are identical for these five examples.
        for name, data, initial in [
            ("credits", words(2, 5, 7, *([0]*126)), (words(3),)),
            ("dispatch", words(2, 3, 2, *([0]*30)), (words(11), words(*([0]*33)))),
            ("meter", words(1, 3, 7), (words(3)+bytes([2, 3, 8])+bytes(253),)),
            ("portfolio", words(1, 3), (words(3, 2, 3, 8, *([0]*126)),)),
            ("queue", words(8, 1), (words(2, 2, 3, *([0]*94)),)),
        ]:
            with self.subTest(name=name):
                text = source(name)
                plain, model = ir.encode_typed(text)
                self.assertIsNone(model)
                checked = text.replace("\ninput ", "\nchecked integers\ninput ")
                if name == "meter":
                    with self.assertRaisesRegex(ValueError, "explicit integer conversion"):
                        analyze(checked)
                    checked = checked.replace("window[i] + step", "u8(u64(window[i]) + step)")
                encoded, model = ir.encode_typed(checked)
                self.assertTrue(model.analysis.entry)
                for data_case in (data, data[:-1]):
                    actual = run(compile_program(encoded)[0], data_case, *initial)
                    reference = run(compile_program(plain)[0], data_case, *initial)
                    self.assertEqual(reference, actual)
                    if data_case == data:
                        self.assertIsNone(actual[0])
                    else:
                        self.assertIsNotNone(actual[0])
                        self.assertEqual(actual[1], initial)

    def test_memory_permissions_before_lowering(self):
        borrow = """struct Cell x:u64 y:u64
account book mut owned rows:Cell[2]
account mirror alias book
with mut book.rows[0] as item
let x:u64 = {}
item.x = x
endwith"""
        for label, src, error in [
            ("raw", borrow.format("load64(book,8)"), "exclusive record borrow"),
            ("raw key", borrow.format("key_at(book,0,book)"), "exclusive record borrow"),
            ("alias", borrow.format("load64(mirror,8)"), "canonical single account"),
            ("uncreated", """account admin signer mut
account vault fresh mut v:u64
callee system "11111111111111111111111111111111"
account rent rentvar
pda vault = ["vault",admin.key]
let before:u64 = load64(vault,0)
create_pda(admin, vault, system, rent)
vault.v = before""", "create PDA"),
            ("direct", "account a mut rows:u64[2]\na.rows[0] = 1", "immutable array"),
            ("slice", "account a mut rows:u64[2]\nslice v = a.rows[0..1]\nv[0] = 1", "immutable array"),
            ("resize", "account a mut n:u64 rows:u64[n<=2]\npush(a.rows,1)", "resize needs"),
            ("length", """struct Board n:u64 cells:u64[n<=3]
fn Board.bad(mut self)
self.n = 4
endfn
account book mut owned queue:Board
book.queue.bad()""", "immutable self.n"),
            ("shape", "struct Item x:u64\nstruct Pack v:Item\nlet p:Pack = Pack(Item(1))",
             "flat scalar record constructor"),
        ]:
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, error):
                analyze("program sample\nchecked integers\n" + src + "\naccept\n")

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_record_copy_and_qualified_call(self):
        src = """program cache
checked integers
struct Cell x:u64 y:u64
fn Cell.copy(self) -> Cell = self
fn Cell.sum(self) -> u64 = self.x + self.y
fn Cell.load64(self) -> u64 = self.sum()
fn pair(a:u64,b:u64) -> Cell
let r:Cell = Cell(a,b)
return r
endfn
input idx:u64
account book mut owned rows:Cell[6]
account other owned value:u64
with mut book.rows[idx] as e
let old:Cell = e
let held:Cell = old.copy()
let next:Cell = pair(e.y,load64(other,0))
e.x = next.load64()
e.y = held.sum()
endwith
accept
"""
        binary = compile_program(ir.encode(src))[0]
        before = words(*range(12)), words(7)
        err, after, _ = run(binary, words(1), *before)
        self.assertIsNone(err)
        self.assertEqual(after, (words(0,1,10,5,*range(4,12)), words(7)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_nested_array_method_scopes(self):
        src = """program queue
checked integers
struct Board n:u64 cells:u64[n<=3]
fn Board.get(self, i:u64) -> u64 = self.cells[i]
fn Board.last(self) -> u64 = self.get(len(self.cells)-1)
fn Board.rotate(mut self)
slice head = self.cells[0..1]
head[0] = self.last()
endfn
account book mut owned queue:Board
book.queue.rotate()
accept
"""
        binary = compile_program(ir.encode(src))[0]
        for n in (0,1,2,3,4):
            with self.subTest(length=n):
                before = words(n,2,3,4)
                err, (after,), _ = run(binary, b"", before)
                if 1 <= n <= 3:
                    self.assertIsNone(err)
                    self.assertEqual(after, words(n,n+1,3,4))
                else:
                    self.assertIsNotNone(err)
                    self.assertEqual(after, before)
