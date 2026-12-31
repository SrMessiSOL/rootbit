"""Only an enabled fixed record may pay its entire balance to an arbitrary keeper.

The application must still enforce its own retirement rules. The compiler
checks the stored byte, distinct writable accounts, ownership and overflow.
Run from the repository root with python -I tests/test_public_bounty.py.
"""
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from rb.dispatch import bundle
from rb.checks.check_bundle import check_bundle

SOLVER=find_spec("z3") is not None
RUNTIME=find_spec("solders") is not None
if RUNTIME:
    from solders.account import Account
    from solders.instruction import AccountMeta,Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorCustom,TransactionErrorInstructionError


PARCEL="""program recycle_parcel
checked integers
input tag:u8
account parcel mut owned phase:u8 enabled:u8 stamp:opaque5
account courier mut
require parcel.phase == 3 else 61
close(parcel, courier, public_bounty(parcel.enabled))
accept
"""
ARCHIVE="""program retire_archive
checked integers
input tag:u8
account archive mut owned pending:u64 payload:opaque4087 released:u8
account keeper mut
require archive.pending == 0 else 72
close(archive, keeper, public_bounty(archive.released))
accept
"""
REFUND="""program return_deposit
checked integers
input tag:u8
account receipt mut owned refund:pubkey
account renter mut
close(receipt, renter, public_refund(receipt.refund))
accept
"""
SIGNED=REFUND.replace("return_deposit","claim_deposit").replace("renter mut","renter mut signer").replace(
    "public_refund(receipt.refund)","receipt.refund")
MINIMAL="""program redeem_coupon
checked integers
input tag:u8
account coupon mut owned enabled:u8
account holder mut
close(coupon, holder, public_bounty(coupon.enabled))
accept
"""
ROUTES=[(31,PARCEL),(32,ARCHIVE),(33,REFUND),(34,SIGNED),(35,MINIMAL)]
ERRORS={"alias":40,"owner.parcel":41,"size.parcel":42,"mut.parcel":43,
        "mut.courier":44,"signer.renter":45,"signer.courier":46}
OPTIONS=dict(decode_first=True,owner_before_size=True,typed_ranges=True,register_alloc=True,errors=ERRORS)
MAX=(1<<64)-1
FUNDS=100_000_000


def linked():
    image=bundle(ROUTES,**OPTIONS)
    report=check_bundle(ROUTES,image,**OPTIONS)
    return image,{h["selectors"][0]:h["fixed_close"] for h in report["handlers"]}


class BountyPolicy(unittest.TestCase):
    def test_refuse_unbound_or_mutable_authority(self):
        wrong=[
            ("parcel mut owned","parcel mut"),
            ("parcel mut owned","parcel owned"),
            ("parcel mut owned","parcel mut owned prefix"),
            ("courier mut","courier"),
            ("parcel, courier,","parcel, parcel,"),
            ("stamp:opaque5","stamp:opaque4095"),
            ("enabled:u8","enabled:u64"),
            ("enabled:u8","enabled:pubkey"),
            ("public_bounty(parcel.enabled)","public_refund(parcel.enabled)"),
            ("public_bounty(parcel.enabled)","parcel.enabled"),
            ("public_bounty(parcel.enabled)","public_bounty(1)"),
            ("public_bounty(parcel.enabled)","public_bounty(tag)"),
            ("public_bounty(parcel.enabled)","public_bounty(parcel.is_writable)"),
            ("public_bounty(parcel.enabled)","public_bounty(parcel.enabled, parcel.phase)"),
            ("public_bounty(parcel.enabled)","public_bounty(courier.enabled)"),
            ("public_bounty(parcel.enabled)","public_bounty(parcel.enabled + 0)"),
            ("close(parcel","parcel.enabled = 1\nclose(parcel"),
            ("accept","require tag == 31 else 62\naccept"),
        ]
        for old,new in wrong:
            candidate=PARCEL.replace(old,new)
            if "courier.enabled" in candidate:
                candidate=candidate.replace("account courier mut","account courier mut enabled:u8")
            self.assertNotEqual(candidate,PARCEL)
            with self.subTest(new=new),self.assertRaises(ValueError):
                bundle([(31,candidate)])
        for source in (SIGNED.replace("renter mut signer","renter mut"),
                       REFUND.replace("public_refund","public_bounty"),
                       PARCEL.replace(", public_bounty(parcel.enabled)","")):
            with self.subTest(source=source),self.assertRaises(ValueError):
                bundle([(31,source)])

    @unittest.skipUnless(SOLVER,"requires Z3")
    def test_boundaries_and_unchanged_key_policies(self):
        image,sites=linked()
        self.assertEqual(set(sites),{31,32,33,34,35})
        for tag,name,size,offset in [(31,"enabled",7,1),(32,"released",4096,4095),(35,"enabled",1,0)]:
            s=sites[tag]
            self.assertTrue(s["public_bounty"])
            self.assertFalse(s["public_refund"] or s["recipient_signer"])
            self.assertEqual((s["authority"],s["authority_offset"],s["authority_width"]),(name,88+offset,1))
            self.assertEqual(s["data_bytes"],size)
            self.assertEqual(s["zero_range"],[40,88+size])
            self.assertEqual(s["credit_range"],[72,80])
            self.assertEqual(s["memset_pc"] is not None,size>=256)
            self.assertEqual(image[120+8*s["authority_pc"]],0x71)  # LDXB, even at the final byte
        for tag in (33,34):
            s=sites[tag]
            self.assertFalse(s["public_bounty"])
            self.assertEqual((s["public_refund"],s["recipient_signer"]),(tag==33,tag==34))
            self.assertEqual(s["authority_offset"],88)
        signed=PARCEL.replace("courier mut","courier mut signer")
        routes=[(31,signed)]
        s=check_bundle(routes,bundle(routes))["handlers"][0]["fixed_close"]
        self.assertTrue(s["public_bounty"] and s["recipient_signer"])

    @unittest.skipUnless(SOLVER,"requires Z3")
    def test_independent_checker_rejects_effect_mutations(self):
        image,sites=linked()
        for tag in (31,32):
            s=sites[tag]
            edits=[(s["authority_pc"],2),(s["authority_pc"]+1,4),(s["credit_pc"],2),
                   (s["stores"][-1],2)]
            if s["memset_pc"] is not None:
                edits.append((s["memset_pc"]-1,4))
            for pc,byte in edits:
                changed=bytearray(image)
                changed[120+pc*8+byte]^=1
                with self.subTest(tag=tag,pc=pc):
                    with self.assertRaises(ValueError) as caught:
                        check_bundle(ROUTES,bytes(changed),**OPTIONS)
                    # The independent effect check must object before the
                    # final byte-for-byte comparison with the rebuilt ELF.
                    self.assertNotIn("image differs from link recipe",str(caught.exception))


@unittest.skipUnless(RUNTIME,"requires solders")
class BountyTransactions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image=bundle(ROUTES,**OPTIONS)
        print("Public close test ELF",len(cls.image),sha256(cls.image).hexdigest())

    def send(self,tag,data,*,error=None,balance=8_000_000,source_write=True,target_write=True,
             foreign=False,alias=False,signed=False,repeat=False,destination=4,image=None):
        # Fresh deterministic banks. The payer is never the beneficiary.
        payer,keeper=(Keypair.from_seed(bytes([i])*32) for i in (1,destination))
        pid,source,external=(Pubkey.from_bytes(bytes([i])*32) for i in (91,92,93))
        target=source if alias else keeper.pubkey()
        vm=LiteSVM()
        vm.warp_to_slot(100_000)
        vm.add_program(pid,self.image if image is None else image)
        vm.airdrop(payer.pubkey(),10**9)
        vm.set_account(source,Account(FUNDS,data,external if foreign else pid))
        if not alias:
            vm.set_account(target,Account(balance,b"other-program-data",external))
        keys=(source,target,payer.pubkey())
        before=[vm.get_account(key) for key in keys]
        ix=Instruction(pid,bytes([tag]),[AccountMeta(source,False,source_write),
                                        AccountMeta(target,signed,target_write)])
        tx=Transaction.new_signed_with_payer([ix,ix] if repeat else [ix],payer.pubkey(),
                                              [payer,keeper] if signed else [payer],vm.latest_blockhash())
        result=vm.send_transaction(tx)
        failed=isinstance(result,FailedTransactionMetadata)
        meta=result.meta() if failed else result
        expected=(TransactionErrorInstructionError(int(repeat),InstructionErrorCustom(error))
                  if error is not None else None)
        self.assertEqual(result.err() if failed else None,expected,result)
        old,recipient,wallet=before
        def funds(account,value):
            return Account(value,account.data,account.owner,account.executable,account.rent_epoch)
        if error is None:
            old=None
            recipient=funds(recipient,balance+FUNDS)
        after=[vm.get_account(key) for key in keys]
        self.assertEqual(after,[old,recipient,funds(wallet,wallet.lamports-meta.fee())])
        self.assertGreater(meta.compute_units_consumed(),0)
        self.assertFalse(any(meta.inner_instructions()))
        self.assertFalse(meta.return_data().data)

    def test_distinct_programs_and_flag_values(self):
        for flag in (0,1,2,255):
            for tag,data in [(31,bytes([3,flag])+b"stamp"),(32,bytes(8)+b"x"*4087+bytes([flag])),
                             (35,bytes([flag]))]:
                with self.subTest(tag=tag,flag=flag):
                    self.send(tag,data,error=None if flag==1 else 9)
        self.send(31,b"\x02\x01stamp",error=61)
        self.send(32,b"\x01"+bytes(7)+b"x"*4087+b"\x01",error=72)
        self.send(31,b"\x03\x01stamp",destination=6)
        self.send(31,b"\x03\x01stamp",signed=True)

    def test_authority_arithmetic_permissions_and_rollback(self):
        valid=b"\x03\x01stamp"
        self.send(31,valid,balance=MAX-FUNDS)
        self.send(31,valid,balance=MAX-FUNDS+1,error=11)
        self.send(31,b"\x03\x00stamp",balance=MAX-FUNDS+1,error=9)
        self.send(31,valid,alias=True,error=40)
        self.send(31,valid,foreign=True,error=41)
        self.send(31,valid[:-1],error=42)
        self.send(31,valid,source_write=False,error=43)
        self.send(31,valid,target_write=False,error=44)
        # Instruction one closes successfully. Instruction two sees the
        # cleared source. Both the debit and the credit must roll back.
        self.send(31,valid,repeat=True,error=41)

    def test_key_and_signature_policies_are_still_enforced(self):
        stored=bytes(Keypair.from_seed(bytes([4])*32).pubkey())
        self.send(33,stored)
        self.send(33,stored,destination=5,error=9)
        self.send(34,stored,signed=True)
        self.send(34,stored,error=45)
        self.send(34,stored,signed=True,destination=5,error=9)
        guarded=PARCEL.replace("courier mut","courier mut signer")
        image=bundle([(31,guarded)],**OPTIONS)
        self.send(31,b"\x03\x01stamp",image=image,error=46)
        self.send(31,b"\x03\x01stamp",image=image,signed=True)


if __name__=="__main__":
    if not SOLVER or not RUNTIME:
        raise SystemExit("install pinned Z3 and solders to run the full public bounty check")
    unittest.main(verbosity=2)
