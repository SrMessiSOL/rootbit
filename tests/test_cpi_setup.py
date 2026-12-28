"""Contract for bounded, layout-preserving CPI chains."""
import unittest
from rb.compiler import compile_program
from rb.ir import encode
from rb.language import SPL, SPL22

HEADER = """program setup
checked integers
input code:u8
account mint mut
account wallet mut
account recipient mut
account owner signer mut
callee spl "{}"
"""
INIT = 'invoke(spl,[write(mint)],[u8(20),u8(0),pubkey(owner.key),u8(0)])'
NONTRANSFER = 'invoke(spl,[write(mint)],[u8(32)])'
CLOSE = 'invoke(spl,[write(wallet),write(recipient),sign(owner)],[u8(9)])'
TRANSFER = 'invoke(spl,[write(wallet),read(mint),write(recipient),sign(owner)],[u8(12),u64(1),u8(0)])'
ISSUE = 'invoke(spl,[write(mint),write(wallet),sign(owner)],[u8(14),u64(1),u8(0)])'
REVOKE = 'invoke(spl,[write(mint),sign(owner)],[u8(6),u8(0),u8(0)])'


class TokenSetup(unittest.TestCase):
    def build(self, target, *calls):
        blob = encode(HEADER.format(target) + '\n'.join((*calls, 'accept', '')))
        for optimized in (False, True):
            compile_program(blob, optimize=optimized)

    def test_supported(self):
        self.build(SPL22, NONTRANSFER, INIT)
        self.build(SPL22, ISSUE, REVOKE)
        self.build(SPL, TRANSFER, CLOSE)

    def test_chain_boundaries(self):
        for target, calls in [
            (SPL22, (TRANSFER, INIT)),
            (SPL22, (NONTRANSFER.replace('32', 'code'), INIT)),
            (SPL22, (NONTRANSFER.replace('u8(32)', 'u8(32),u8(0)'), INIT)),
            (SPL22, (NONTRANSFER.replace('write(', 'read('), INIT)),
            (SPL22, (ISSUE, REVOKE, INIT)),
            (SPL, (NONTRANSFER, INIT)),
            (SPL, (TRANSFER, CLOSE, TRANSFER)),
            (SPL22, (NONTRANSFER, CLOSE)),
        ]:
            for optimized in (False, True):
                with self.subTest(target=target, calls=calls, optimized=optimized):
                    blob = encode(HEADER.format(target) + '\n'.join((*calls, 'accept', '')))
                    with self.assertRaisesRegex(ValueError, 'unsupported CPI sequence'):
                        compile_program(blob, optimize=optimized)

    def test_create_then_initialize(self):
        src = f"""program allocation
checked integers
input count:u64
account fee signer mut
account state signer mut
account other mut
callee sys "11111111111111111111111111111111"
callee spl "{SPL22}"
invoke(sys,[write_sign(fee),write_sign(state)],[u8(0),u8(0),u8(0),u8(0),u64(count),u64(170),pubkey(spl.key)])
invoke(spl,[write(state)],[u8(32)])
accept
"""
        for optimized in (True, False):
            compile_program(encode(src),optimize=optimized)
            for old,new in (("write(state)","write(other)"),("u64(170)","u64(count)"),
                            ("u64(170)","u64(10241)"),("pubkey(spl.key)","pubkey(fee.key)"),
                            ("u8(32)","u8(9)")):
                with self.subTest(old=old,new=new,optimized=optimized):
                    with self.assertRaisesRegex(ValueError, "unsupported CPI sequence"):
                        compile_program(encode(src.replace(old,new)),optimize=optimized)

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

    def test_retire_only_the_matching_authority(self):
        src = f"""program retire
checked integers
input tag:u8
account wallet mut token
account receiver mut signer
account state mut owned version:u8
account other mut signer
callee spl "{SPL}"
pda state = ["state"]
invoke(spl,[write(wallet),write(receiver),sign(state)],[u8(9)])
close_pda(state,receiver)
accept
"""
        for optimized in (True,False):
            compile_program(encode(src),optimize=optimized)
            for old,new in (("close_pda(state,receiver)","close_pda(state,other)"),
                            ("sign(state)","sign(other)"),("u8(9)","u8(tag)")):
                with self.subTest(new=new), self.assertRaises(ValueError):
                    compile_program(encode(src.replace(old,new)),optimize=optimized)
