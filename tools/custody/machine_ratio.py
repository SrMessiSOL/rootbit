"""Cut-point certificate for the stand-alone 112-slot floor helper in vesting."""
from hashlib import sha256
from struct import iter_unpack

import z3 as z

from rb import cutproof
from rb.branches import compare, word
from rb.helperproof import B, alu, jumps, math, product_bounds, quotient_bounds
from tools.custody.proof_model import check
from tools.custody.proofs import prove_ratio


def transition(code, start, incoming, expected):
    """Consume each expected symbolic edge exactly once in actual binary PC space."""
    stops = {dest for _, dest, _ in expected}
    missing = list(expected)
    pending = [(start, incoming.copy(), z.BoolVal(True))]
    visits = 0
    while pending:
        pc, r, path = pending.pop()
        while pc not in stops:
            visits += 1
            check(0 <= pc < 108 and visits <= 160, "unbounded ratio edge")
            op, pair, off, imm = code[pc]
            pc += 1
            d, s, base = pair & 15, pair >> 4, op & ~8
            check(d < 10 and s < 10, "invalid ratio register")
            if op == 5:
                check(pair == imm == 0 and off >= 0, "invalid ratio jump")
                pc += off
                continue
            if op == 0x18:
                check(s == off == 0 and code[pc][:3] == (0, 0, 0), "invalid ratio literal")
                r[d] = word((imm & 0xffffffff) | (code[pc][3] << 32))
                pc += 1
                continue
            check(imm == 0 if op & 8 else s == 0, "invalid ratio encoding")
            rhs = r[s] if op & 8 else word(imm)
            if base in jumps:
                check(off >= 0, "backward ratio edge")
                condition = compare[jumps[base]](r[d], rhs)
                if not z.is_false(z.simplify(condition)):
                    pending.append((pc+off, r.copy(), z.And(path, condition)))
                if z.is_true(z.simplify(condition)):
                    break
                path = z.And(path, z.Not(condition))
            else:
                check(off == 0, "invalid ratio arithmetic")
                if base == 0xb7:
                    r[d] = rhs
                elif op == 0x67 and imm == 32:
                    r[d] = r[d]*B  # bv64 left shift by 32
                else:
                    check(base in alu and alu[base] in math, "unknown ratio opcode")
                    r[d] = math[alu[base]](r[d], rhs)
        else:
            for i, (guard, dest, live) in enumerate(missing):
                if pc == dest and z.is_true(z.simplify(guard == path)):
                    for reg, term in live.items():
                        check(z.is_true(z.simplify(r[reg] == term)),
                              f"incorrect ratio register r{reg} on edge {start}->{pc}")
                    missing.pop(i)
                    break
            else:
                raise ValueError(f"unrecognized ratio edge {start}->{pc}: {path}")
    check(not missing, f"missing ratio edge at {start}")


def certify_floor(raw):
    """Link decoded register transitions to the repository's Euclidean-division lemmas."""
    code = list(iter_unpack("<BBhi", raw))
    check(len(code) == 112 and code[108:] == [(0xb7, 5, 0, 0), (0x95, 0, 0, 0),
                                            (0xb7, 5, 0, 1), (0x95, 0, 0, 0)], "ratio return drift")
    yes = z.BoolVal(True)
    div, mod, lt, ge = z.UDiv, z.URem, z.ULT, z.UGE
    a, b, d, h, l = z.BitVecs("allocation elapsed duration high low", 64)
    a0, a1, b0, b1 = mod(a, B), div(a, B), mod(b, B), div(b, B)
    first = b0*a1 + div(a0*b0, B)
    cross = a0*b1 + first

    def state(hi, lo, den=d):
        return {0: lo, 2: hi, 4: den, 9: word(B)}

    # The handler supplies floor mode in r5. Other rounding modes are unreachable.
    product = [(d == 0, 110, {})]
    for cond, carry in ((ge(cross, first), 0), (lt(cross, first), B)):
        product.append((z.And(d != 0, cond), 32, state(a1*b1 + carry + div(cross, B), a*b)))
    transition(code, 0, {2: a, 3: b, 4: d, 5: word(0)}, product)
    product_bounds()

    top = h*B + div(l, B)
    small = div(mod(l, B) + mod(top, d)*B, d) + div(top, d)*B
    selection = [(ge(h, d), 110, {}), (z.And(lt(h, d), h == 0), 108, {0: div(l, d)}),
                 (z.And(lt(h, d), h != 0, ge(d, B)), 51, state(h, l)),
                 (z.And(lt(h, d), h != 0, lt(d, B)), 108, {0: small})]
    transition(code, 32, state(h, l), selection)
    # Translate only the labels for the existing proof of the exact live expressions.
    cutproof.link(40, state(h, l), [(g, {110: 144, 108: 142, 51: 59}[pc], v) for g, pc, v in selection])

    m = div(word(-1), d)
    carry = div(div(l, B)*m + div(mod(l, B)*m, B), B)
    transition(code, 51, state(h, l), [(m == 1, 67, state(h, l)),
                                      (m != 1, 67, state(h*m + carry, l*m, d*m))])
    quotient_bounds()

    split = {3: div(d, B), 4: mod(d, B), 9: div(d, B)*B,
             2: h, 6: div(l, B), 0: mod(l, B)}
    transition(code, 67, state(h, l), [(yes, 74, split)])
    cutproof.link(94, state(h, l), [(yes, 102, split)])
    H, L, R, T, A = z.BitVecs("H L R T A", 64)
    step = H*B
    q = div(R, H)
    left, right = mod(R, H)*B + T, q*L
    borrow, wrap, again = lt(left, right), lt(left+step, step), lt(left+step, right-L)
    cases = [(z.Not(borrow), 0), (z.And(borrow, wrap), 1),
             (z.And(borrow, z.Not(wrap), z.Not(again)), 1), (z.And(borrow, z.Not(wrap), again), 2)]
    for upper in (True, False):
        inputs = {3: H, 4: L, 2: R, 9: step}
        inputs.update({6: T, 0: A} if upper else {0: T, 7: A})
        edges = []
        for guard, n in cases:
            outputs = ({9: step, 2: left+step*n-(right-L*n), 3: H, 4: L, 7: (q-n)*B, 0: A}
                       if upper else {0: A+(q-n)})
            edges.append((guard, 92 if upper else 108, outputs))
        transition(code, 74 if upper else 92, inputs, edges)
        cutproof.link(102 if upper else 123, inputs,
                      [(g, 123 if upper else 142, v) for g, _, v in edges])

    # One digit consumes R*B+T = q*D+r, 0<=r<D. Compose both steps.
    D, R0, t1, t0, q1, q0, r1, r0 = z.Reals("D R0 t1 t0 q1 q0 r1 r0")
    s = z.SolverFor("QF_NRA")
    s.set(timeout=5000)
    s.add(D >= 1, R0*B+t1 == q1*D+r1, r1*B+t0 == q0*D+r0, r0 >= 0, r0 < D,
          q1 >= 0, q1 < B, q0 >= 0, q0 < B)
    check(s.check((R0*B+t1)*B+t0 != (q1*B+q0)*D+r0) == z.unsat, "unlinked quotient digits")
    return dict(status="proved", sha256=sha256(raw).hexdigest(), slots=len(code), mode="floor",
                bounds=prove_ratio(), decoded_blocks=[0, 32, 51, 67, 74, 92, 108, 110])
