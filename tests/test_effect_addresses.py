"""Independent fixed ABI checks for address arithmetic and bounded zero fill."""
import unittest
from importlib.util import find_spec

if find_spec("z3"):
    import z3 as z
    from rb.checks import promise_vm as vm
    from rb.sbpf import MEMSET


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class AddressEffects(unittest.TestCase):
    def execute(self, code, memory, **options):
        return list(vm.execute(code+[(0x95,0,0,0)], memory, set(memory), **options))

    def test_both_orders(self):
        for index in (0,1,2,7,31):
            value=z.FreshConst(z.BitVecSort(64))
            mem={(1,40+index*32,8):value}
            for pair,target in [(0x12,2),(0x21,1)]:
                code=[(0xb7,2,0,index),(0x27,2,0,32),(0x0f,pair,0,0),(0x79,target<<4,40,0)]
                (guard,status,after),=self.execute(code,mem)
                self.assertTrue(z.is_true(z.simplify(guard)))
                self.assertTrue(z.eq(status,value))
                self.assertEqual(after,mem)

    def test_reject_other_pointer_arithmetic(self):
        for code in [[(0x0f,0x12,0,0)], [(0x0f,0x11,0,0)],
                     [(0xb7,2,0,0),(0x1f,0x12,0,0)],
                     [(0xb7,2,0,1),(0x67,2,0,40),(0x0f,0x12,0,0)]]:
            with self.assertRaises(ValueError):
                self.execute(code,{})

    def test_only_complete_writable_words_may_be_cleared(self):
        base=(1,24,8)
        tail=(1,32,8)
        untouched=(1,40,8)
        mem={loc:vm.word(i) for i,loc in enumerate((base,tail,untouched),1)}
        writable={base,tail}
        def clear(count=16,fill=0,enabled=True):
            code=[(0x07,1,0,24),(0xb7,2,0,fill),(0xb7,3,0,count),
                  (0x85,0,0,MEMSET),(0xb7,0,0,0)]
            return self.execute(code,mem,writable_fields=writable,clear_regions=enabled)
        (_,_,after),=clear()
        self.assertEqual([after[k].as_long() for k in mem],[0,0,3])
        for kw in (dict(enabled=False),dict(enabled=1),dict(count=15),dict(count=24),dict(fill=1),dict(count=0)):
            with self.assertRaises(ValueError):
                clear(**kw)
