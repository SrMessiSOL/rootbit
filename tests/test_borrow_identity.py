"""Arithmetic obligation for fused_borrow in the word quotient loop.

At each radix digit the incoming borrow is at most the clamped estimate q.
The first borrow is zero. The outgoing borrow must satisfy the same bound
and reconstruct the exact signed difference with the written digit.
These checks concern the integer recurrence, independently of any emitter.
"""
from importlib.util import find_spec
import unittest


B = 1 << 32
MAX = B * B - 1


def digit(word, d, q, borrow):
    t = ((B - d) * q + word) - borrow
    return t % B, q - t // B


class BorrowIdentity(unittest.TestCase):
    @unittest.skipUnless(find_spec("z3"), "requires z3-solver")
    def test_digit_proof(self):
        import z3

        # Prove the product bound even over the reals, then overapproximate
        # d*q by a fresh integer m in that interval. This leaves only linear
        # integer arithmetic and division by a positive constant.
        d, q = z3.Reals("d q")
        products = z3.SolverFor("QF_NRA")
        products.add(0 <= d, d <= B - 1, 0 <= q, q <= B - 1)
        products.add(z3.Or(d*q < 0, d*q > (B - 1)*q,
                           (B - d)*q != B*q - d*q))
        self.assertEqual(products.check(), z3.unsat)

        m, q, word, borrow = z3.Ints("m q word borrow")
        premises = [0 <= q, q < B, 0 <= m, m <= (B - 1)*q,
                    0 <= word, word < B, 0 <= borrow, borrow <= q]
        # Prior lowering subtracts the low digit and carries the high one.
        p = m + borrow
        diff = word + B - p % B
        old_digit = diff % B
        old_borrow = p / B + 1 - diff / B
        product = B*q - m
        t = product + word - borrow
        new_digit, new_borrow = t % B, q - t / B
        valid = z3.And(
            0 <= product, product <= MAX, product + word <= MAX,
            0 <= t, t <= MAX, 0 <= new_digit, new_digit < B,
            0 <= new_borrow, new_borrow <= q,
            new_digit - B*new_borrow == word - p,
            new_digit == old_digit, new_borrow == old_borrow,
        )
        proof = z3.SolverFor("QF_LIA")
        proof.add(*premises, z3.Not(valid))
        self.assertEqual(proof.check(), z3.unsat)

        # An omitted incoming borrow must be detected. This witness is
        # reachable after subtracting 1*1 from a lower digit of zero.
        wrong = product + word
        control = z3.SolverFor("QF_LIA")
        control.add(*premises, q == 1, m == 0, borrow == 1, word == 0,
                    z3.Or(wrong % B != old_digit, q - wrong / B != old_borrow))
        self.assertEqual(control.check(), z3.sat)

    def test_boundaries(self):
        # Include t = 0 and t = MAX, and both sides of a low-digit borrow.
        for q in (0, 1, B // 2, B - 1):
            for d in (0, 1, B // 2, B - 1):
                for borrow in {0, q // 2, q}:
                    low = (d*q + borrow) % B
                    for word in {0, B - 1, max(0, low - 1), low, min(B - 1, low + 1)}:
                        with self.subTest(word=word, d=d, q=q, borrow=borrow):
                            high, expected = divmod(word - d*q - borrow, B)
                            self.assertEqual(digit(word, d, q, borrow), (expected, -high))

    def test_borrow_chain(self):
        # Compare the four- and five-digit recurrences with one unbounded
        # signed subtraction. Exercise propagation through zero digits.
        for width in (4, 5):
            modulus = B**width
            for q in (1, B - 1):
                for divisor in (1, modulus // 2 + 1, modulus - 1):
                    for words in (0, modulus - 1, (divisor*q) % modulus):
                        result = borrow = 0
                        for i in range(width):
                            place = B**i
                            out, borrow = digit(words // place % B, divisor // place % B,
                                                q, borrow)
                            self.assertTrue(0 <= borrow <= q)
                            result += out * place
                        self.assertEqual(result - borrow * modulus, words - divisor*q)
