"""Closing an account must clear exactly its data, including non-word tails."""
import unittest
from unittest.mock import patch
from rb.compiler import Compiler,compile_program
from rb.ir import encode

class CloseTail(unittest.TestCase):
    def test_aligned_suffix(self):
        for whole in (0,8,32):
            for tail in range(8):
                size=whole+tail
                if not size: continue
                fields=" ".join(f"field{i}:u8" for i in range(size))
                source=f"""program redeem
account ticket signer mut owned {fields}
account refund mut
require ticket.field0 == 1
close(ticket, refund)
accept
"""
                writes=[]
                original=Compiler.store
                def capture(self,base,off,src,size=8):
                    if off>=88 and base!=10:
                        writes.append((off-88,size))
                    return original(self,base,off,src,size)
                with patch.object(Compiler,"store",capture):
                    compile_program(encode(source))
                self.assertEqual([i for start,n in writes for i in range(start,start+n)],list(range(size)))
                self.assertTrue(all(start % n == 0 for start,n in writes))
                self.assertEqual(len(writes),whole//8+tail.bit_count())
