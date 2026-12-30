"""Independent clock/event contracts on exact Rootbit ELF bytes."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import pack
import unittest
from rb.checks.promises import certify

CLOCK = """program epoch
checked integers
input requested:u64
account meter signer mut owned last:u64
let now:u64 = clock_slot()
require requested <= now else 71
meter.last = now
log64(7, now, requested, 0, 0)
accept
"""
CLOCK_RULE = """source case.root
input requested:u64
account meter signer mut owned last:u64
clock success
allow requested <= clock
set meter.last = clock
event 7; clock; requested; 0; 0
"""
TASK = """program task
checked integers
input threshold:u64
account state mut owned status:u8 reserved:opaque7 last:u64
require state.lamports != 0 else 71
require state.status == 0 else 72
let now:u64 = clock_slot()
require state.last <= now else 73
require threshold < now - state.last else 73
state.status = 1
log64(8, now, state.last, threshold, 0)
accept
"""
TASK_RULE = """source case.root
input threshold:u64
account state mut owned status:u8 reserved:opaque7 last:u64
clock success
allow state.lamports != 0
allow state.status == 0
allow clock > state.last + threshold
set state.status = 1
keep state.last
event 8; clock; state.last; threshold; 0
"""


class ClockEvents(unittest.TestCase):
    def verify(self,source,rule):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"case.root").write_text(source)
            contract = root/"case.promise"
            contract.write_text(rule)
            image, report = certify(contract)
            self.assertEqual(report["elf_sha256"],sha256(image).hexdigest())
            binary = root/"case.elf"
            binary.write_bytes(image)
            self.assertEqual(certify(contract,against=binary)[1]["claims"],report["claims"])
            print("Clock/event ELF",source.splitlines()[0],report["elf_sha256"],report["claims"])
            return image,report

    def test_exact_clock_and_event(self):
        image,report = self.verify(CLOCK,CLOCK_RULE)
        self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved",Event="proved"))
        from solders.account import Account
        from solders.instruction import AccountMeta,Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        for slot,requested in ((0,0),(100,99),(100,101)):
            vm = LiteSVM()
            vm.warp_to_slot(slot)
            payer,state = Keypair(),Keypair()
            pid = Pubkey.new_unique()
            vm.add_program(pid,image)
            vm.airdrop(payer.pubkey(),10**9)
            vm.set_account(state.pubkey(),Account(10**8,pack("<Q",23),pid))
            ix = Instruction(pid,pack("<Q",requested),[AccountMeta(state.pubkey(),True,True)])
            tx = Transaction.new_signed_with_payer([ix],payer.pubkey(),[payer,state],vm.latest_blockhash())
            got = vm.send_transaction(tx)
            failed = isinstance(got,FailedTransactionMetadata)
            self.assertEqual(failed,requested>slot)
            meta = got.meta() if failed else got
            expected = [] if failed else ["Program log: "+", ".join(map(hex,(7,slot,requested,0,0)))]
            self.assertEqual([line for line in meta.logs() if line.startswith("Program log: 0x")],expected)
            self.assertEqual(vm.get_account(state.pubkey()).data,pack("<Q",23 if failed else slot))

    def test_opaque_frame_and_nonsigner_clock(self):
        _,report = self.verify(TASK,TASK_RULE)
        self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved",Event="proved"),report)

    def test_wrong_event_and_missing_context(self):
        _,wrong = self.verify(CLOCK,CLOCK_RULE.replace("event 7;","event 8;"))
        self.assertEqual(wrong["claims"]["Event"],"refuted")
        with self.assertRaisesRegex(ValueError,"unsupported external or local call"):
            self.verify(CLOCK,CLOCK_RULE.replace("clock success\n","").replace("allow requested <= clock","allow requested <= 100").replace("set meter.last = clock","set meter.last = 100").replace("; clock;","; 100;"))


if __name__ == "__main__":
    unittest.main()
