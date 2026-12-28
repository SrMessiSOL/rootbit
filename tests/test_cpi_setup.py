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
