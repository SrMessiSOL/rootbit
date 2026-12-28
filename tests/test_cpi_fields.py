"""Compatibility of repeated roles and fixed-width CPI data from dc3bf6d."""
import unittest
from importlib.util import find_spec
from struct import pack
from rb.compiler import compile_program
from rb.ir import encode
from rb.language import SPL


class CpiFields(unittest.TestCase):
    @unittest.skipUnless(find_spec("solders"), "signed VM required")
    def test_observed_repeated_role_bytes_and_rollback(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from scale.foundation import extra as e
        # System rejects the payload. The real inner trace must still
        # contain the published Keccak-256("abc") vector and both roles.
        src = """program forwarding
checked integers
input nonce:u64
account authority signer
callee target "11111111111111111111111111111111"
invoke(target,[sign(authority),read_again(authority)],[u8(254),keccak256([u8(97),u8(98),u8(99)]),u64(nonce)])
accept
"""
        ix = Instruction(e.CORE_ID, pack("<Q", 910),
                         [AccountMeta(e.FUND, True, False), AccountMeta(e.SYSTEM, False, False)])
        body = bytes.fromhex("fe4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")
        case = e.Case("repeat", {e.FUND: Account(e.CASH, b"", e.SYSTEM)}, [ix], {},
                      "InvalidInstructionData",
                      inner=((0, 2, e.SYSTEM, (e.FUND, e.FUND), body+bytes(ix.data)),))
        for compact in (False, True):
            binary = compile_program(encode(src), compact_cpi=compact)[0]
            e.replay(binary, case, e.signed(case), case.error)

    def test_read_again_and_digest(self):
        src = f"""program forwarding
checked integers
input nonce:u64
account authority signer
callee spl "{SPL}"
invoke(spl,[sign(authority),read_again(authority)],[keccak256([u8(1),pubkey(authority.key),u64(nonce)])])
accept
"""
        for optimized in (True,False):
            _, asm = compile_program(encode(src),optimize=optimized)
            self.assertEqual(asm.count("call sol_keccak256"),1)
        for old,new in (("sign(authority),",""),("u8(1)","u8(256)"),
                        ("u64(nonce)","u8(nonce)"),("pubkey(authority.key)","pubkey(nonce)")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                compile_program(encode(src.replace(old,new)))
