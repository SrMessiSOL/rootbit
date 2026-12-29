"""Terminal log capability checks and independent fixed migration fixtures."""
import unittest
from rb import ir
from rb.compiler import compile_program

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM=None

def build(statements):
    return ir.encode("program sample\nchecked integers\n"+statements+"\naccept")

def execute(source, args=b'', data=None):
    program=Pubkey.new_unique()
    vm=LiteSVM()
    vm.add_program(program,compile_program(build(source),register_alloc=True,typed_ranges=True)[0])
    payer=Keypair.from_seed(bytes([74])*32)
    vm.airdrop(payer.pubkey(),100000000)
    key=Pubkey.new_unique()
    accounts=[]
    if data is not None:
        vm.set_account(key,Account(4000000,data,program))
        accounts.append(AccountMeta(key,False,True))
    ix=Instruction(program,args,accounts)
    tx=Transaction.new_signed_with_payer([ix],payer.pubkey(),[payer],vm.latest_blockhash())
    status=vm.send_transaction(tx)
    failed=isinstance(status,FailedTransactionMetadata)
    meta=status.meta() if failed else status
    return failed,meta.logs(),program,vm.get_account(key)

class Boundaries(unittest.TestCase):
    def test_text_capability(self):
        raw=build('log_text("ready")')
        self.assertTrue(ir.header(raw)[1]&ir.TEXT_LOG)
        with self.assertRaises(ValueError):
            ir.decode(raw[:5]+bytes([raw[5]^16])+raw[6:])
        with self.assertRaises(ValueError):
            ir.decode(raw.replace(b'7265616479',b'ff65616479'))

    def test_rejected_sources(self):
        for source in ('log_text("")','log_text(5)','log_program_id(1)',
                       'log_text("'+('a'*121)+'")','log_text("ok")\nrequire 1 == 0',
                       'input v:u8\nlog_ascii8("",v,"")',
                       'account item mut owned grow from 8 x:u64',
                       'account item mut owned grow from 9 x:u64',
                       'account item mut owned grow from xyz x:u64'):
            with self.subTest(source=source),self.assertRaises(ValueError):
                compile_program(build(source))

    @unittest.skipUnless(LiteSVM,'solders required')
    def test_distinct_id_and_unicode(self):
        failed,logs,pid,_=execute('log_text("caf\u00e9")\nlog_program_id()')
        self.assertFalse(failed)
        self.assertIn("Program log: caf\u00e9",logs)
        self.assertIn("Program log: "+str(pid),logs)

    @unittest.skipUnless(LiteSVM,'solders required')
    def test_ascii_boundaries(self):
        for n in range(9):
            prefix='p'*n
            src='input tag:u8 v:u64\nlog_ascii8("'+prefix+'",v,"tail")'
            failed,logs,_,_=execute(src,b'\0abcdefgh')
            self.assertFalse(failed)
            self.assertIn('Program log: '+prefix+'abcdefghtail',logs)
        for i in range(8):
            data=bytearray(b'\0abcdefgh')
            data[1+i]=128
            self.assertTrue(execute(src,bytes(data))[0])

    @unittest.skipUnless(LiteSVM,'solders required')
    def test_single_account_abi_and_repeated_scratch(self):
        head = 'input id:u64\naccount item mut owned flag:u8\nitem.flag = 1\n'
        src = head + 'log_ascii8("ref ",id,".")\nlog_program_id()'
        failed, logs, pid, item = execute(src, b'ABCDEFGH', b'\0')
        self.assertFalse(failed)
        self.assertIn('Program log: ref ABCDEFGH.', logs)
        self.assertIn('Program log: '+str(pid), logs)
        self.assertEqual(item.data, b'\1')
        failed, _, _, item = execute(src, b'ABCDEFG\xff', b'\0')
        self.assertTrue(failed)
        self.assertEqual(item.data, b'\0')
        compile_program(build(('log_text("' + 'a'*120 + '")\n')*36))

    @unittest.skipUnless(LiteSVM,'solders required')
    def test_migrate_inventory(self):
        src='account item mut owned grow from 2 stock:u16 category:u8\nitem.category = 9'
        for n in (0,1,2,3,4):
            original=bytes(range(n))
            failed,_,_,state=execute(src,data=original)
            self.assertEqual(failed,n!=2)
            self.assertEqual(state.data,original if n!=2 else original+bytes([9]))
