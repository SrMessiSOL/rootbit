"""Lower exact u128 products with one checked floor division."""


def ratio(lower, x, y, d, extra=None):
    # A known factor supplies a cheap exact bound on the other operand.
    # A two-term denominator needs its original carry.
    if extra is None:
        for factor, variable in ((x, y), (y, x)):
            if factor.hi == "0" and factor.lo.isdecimal():
                return _scaled(lower, variable, int(factor.lo), d)
    if lower.word_quotients and _room_for_blocks(lower.out):
        return _select(lower, x, y, d, extra)
    return _full(lower, x, y, d, extra)


def _room_for_blocks(rows):
    # Count emitted loops, including the caller of an inlined function.
    # Local scope stacks can be reset during inlining. Leave room for
    # the block, digit and addback loops under the frontend limit of 8.
    depth = sum(row.startswith(("for ", "while ")) for row in rows) - rows.count("done")
    return depth + 3 <= 8


def _scaled(lower, value, scale, d):
    import ast
    from .numeric import Value
    from .wide import M

    emit = lower.out.append
    if not scale:
        lower.guard(f"({d.lo} | {d.hi}) != 0")
        return "0", "0"
    lo, hi = lower.bind("0", True), lower.bind("0", True)
    wide_flag = lower.bind(f"{value.hi} | {d.hi}", True)
    emit(f"if {value.lo} > {M // scale}")
    emit(f"{wide_flag} = 1")
    emit("end")
    emit(f"if {wide_flag} == 0")
    lower.guard(f"{d.lo} != 0")
    emit(f"{lo} = ({value.lo} * {scale}) / {d.lo}")
    emit("else")
    # Prove x * scale fits two limbs before using checked u128 multiply.
    # Splitting floor(MAX_U128 / scale) avoids overflowing the test itself.
    high_limit, low_limit = divmod(((1 << 128) - 1) // scale, 1 << 64)
    oversized = lower.bind("0", True)
    emit(f"if {value.hi} > {high_limit}")
    emit(f"{oversized} = 1")
    emit("else")
    emit(f"if {value.hi} == {high_limit}")
    emit(f"if {value.lo} > {low_limit}")
    emit(f"{oversized} = 1")
    emit("end")
    emit("end")
    emit("end")
    factor = Value("u128", str(scale))
    emit(f"if {oversized} == 0")
    product = lower.binary(ast.Mult(), value, factor)
    result = lower.binary(ast.Div(), product, d)
    emit(f"{lo} = {result.lo}")
    emit(f"{hi} = {result.hi}")
    emit("else")
    wide = _full(lower, value, factor, d, None)
    emit(f"{lo} = {wide[0]}")
    emit(f"{hi} = {wide[1]}")
    emit("end")
    emit("end")
    return lo, hi


def _select(lower, x, y, d, extra):
    """The caller evaluated all operands. No user write or call intervenes."""
    from .wide import M

    emit = lower.out.append
    lo, hi = lower.bind("0", True), lower.bind("0", True)
    parts = [x.hi, y.hi, d.hi]
    if extra is not None:
        parts.append(extra.hi)
    wide = lower.bind(" | ".join(parts), True)
    emit(f"if {wide} == 0")
    emit(f"if {x.lo} != 0")
    emit(f"if {y.lo} > {M} / {x.lo}")
    emit(f"{wide} = 1")
    emit("end")
    emit("end")
    if extra is not None:
        emit(f"if {extra.lo} > {M} - {d.lo}")
        emit(f"{wide} = 1")
        emit("end")
    emit("end")
    emit(f"if {wide} == 0")
    divisor = d.lo if extra is None else lower.bind(f"{d.lo} + {extra.lo}")
    lower.guard(f"{divisor} != 0")
    emit(f"{lo} = ({x.lo} * {y.lo}) / {divisor}")
    emit("else")
    low, high = _full(lower, x, y, d, extra, blocks=True)
    emit(f"{lo} = {low}")
    emit(f"{hi} = {high}")
    emit("end")
    return lo, hi


def _full(lower, x, y, d, extra, *, blocks=False):
    base = 1 << 32
    bind = lower.bind
    emit = lower.out.append

    def limbs(value, factor=False):
        words = (value.lo,) if blocks and factor and value.hi == "0" else (value.lo, value.hi)
        return [bind(f"{word} {op} {base}") for word in words for op in ("%", "/")]

    a, b, den = limbs(x, True), limbs(y, True), limbs(d)
    if extra is None and y.hi == "0" and y.lo.isdecimal():
        b = b[:2]
    z = [] if blocks else [bind("0", True) for _ in range(8)]
    # Each partial sum is bounded by (B-1)^2 + 2(B-1).
    for i, left in enumerate(a):
        carry = "0"
        for j, right in enumerate(b):
            # The first row creates the digits. Each later row adds one
            # new high digit. Consume each carry once from the saved sum.
            if i+j == len(z):
                tmp = bind(f"{left} * {right} + {carry}")
                z.append(bind(f"{tmp} % {base}", True))
            else:
                tmp = bind(f"{left} * {right} + {z[i+j]} + {carry}")
                emit(f"{z[i+j]} = {tmp} % {base}")
            carry = f"({tmp} / {base})" if blocks else bind(f"{tmp} / {base}")
        if blocks:
            z.append(bind(carry, True))
        else:
            emit(f"{z[i + len(b)]} = {carry}")
    z.extend(bind("0", True) for _ in range(8-len(z)))
    if extra is not None:
        carry = "0"
        for i, w in enumerate(limbs(extra)):
            total = bind(f"{den[i]} + {w} + {carry}")
            den[i] = bind(f"{total} % {base}")
            carry = bind(f"{total} / {base}")
        den.append(carry)
        z.append(bind("0", True))
    rem = z[4:]

    def subtract(high=rem):
        carry = "1"
        diff = []
        for v, w in zip(high, den, strict=True):
            tmp = bind(f"{v} + {base - 1} - {w} + {carry}")
            diff.append(tmp)
            carry = bind(f"{tmp} / {base}")
        return carry, diff

    # high half < denominator iff denominator is nonzero and quotient fits.
    if blocks:
        # This path only consumes the carry. Do not spill a difference
        # for a subtraction that never writes back to the remainder.
        carry = "1"
        for v, w in zip(rem, den, strict=True):
            carry = bind(f"({v} + {base-1} - {w} + {carry}) / {base}")
        lower.guard(f"{carry} == 0")
        return _blocks(lower, z, den, base)
    lower.guard(subtract()[0] + " == 0")
    rounds = "128"
    if extra is None and len(b) == 2:
        # x < d implies floor(x*y/d) < y. Every leading zero quotient
        # bit only shifts the combined register. Skip all of them at once.
        # Descending writes cannot overwrite lower, still-needed digits.
        bits = max(1, (int(y.lo) - 1).bit_length())
        words, shift = divmod(128 - bits, 32)
        count = bind("128", True)
        emit(f"if {lower.order(x, d)} == 0")
        for i in reversed(range(8)):
            source = i - words
            if source < 0:
                digit = "0"
            elif not shift:
                digit = z[source]
            else:
                divisor = 1 << (32 - shift)
                digit = f"({z[source]} % {divisor}) * {1 << shift}"
                if source:
                    digit += f" + {z[source - 1]} / {divisor}"
            emit(f"{z[i]} = {digit}")
        emit(f"{count} = {bits}")
        emit("end")
        rounds = f"{bind(count)} limit 128"
    elif lower.skip_quotient_zeros:
        # The high half R passed the original nonzero/fit guard. The
        # next base-B digit is zero iff R*B + z[3] < D. Test the extra
        # top limb separately, then compare all m lower limbs with D
        # using the original carry chain (including bit 128 of d+extra).
        # In that case 32 restoring rounds are exactly one digit shift.
        # Otherwise leave the current words untouched. The remaining
        # bit loop can handle every quotient, including the full 128 bits.
        count = bind("128", True)
        lower.serial += 1
        emit(f"for __rbi_prefix{lower.serial} in 0..3")
        enough, _ = subtract(z[3:-1])
        emit(f"if ({z[-1]} | {enough}) != 0")
        emit("break")
        emit("end")
        for i in reversed(range(1, len(z))):
            emit(f"{z[i]} = {z[i-1]}")
        emit(f"{z[0]} = 0")
        emit(f"{count} = {count} - 32")
        emit("done")
        rounds = f"{bind(count)} limit 128"
    lower.serial += 1
    emit(f"for __rbi_div{lower.serial} in 0..{rounds}")
    top = "0"
    for v in z:
        tmp = bind(f"{v} * 2 + {top}")
        emit(f"{v} = {tmp} % {base}")
        top = bind(f"{tmp} / {base}")
    enough, diff = subtract()
    emit(f"if ({top} | {enough}) == 1")
    for v, w in zip(rem, diff):
        emit(f"{v} = {w} % {base}")
    emit(f"{z[0]} = {z[0]} + 1")
    emit("end")
    emit("done")
    return tuple(bind(f"{z[i]} + {z[i + 1]} * {base}") for i in (0, 2))


def _blocks(lower, z, digits, base):
    """Long division of P < D*B^4, in one or two 64-bit quotient blocks."""
    bind = lower.bind
    emit = lower.out.append
    den = [bind(v, True) for v in digits]

    def loop(name, limit):
        lower.serial += 1
        emit(f"for __rbi_{name}{lower.serial} in 0..{limit}")

    def shift(words, n, low="0"):
        for i in reversed(range(n, len(words))):
            emit(f"{words[i]} = {words[i-n]}")
        for i in range(n):
            emit(f"{words[i]} = {low}")

    # Scale P and D by the same power of two. Because P < D*B^4,
    # left alignment of D also leaves enough room for every bit of P.
    loop("align", len(den) - 1)
    emit(f"if {den[-1]} != 0")
    emit("break")
    emit("end")
    shift(den, 1)
    shift(z, 1)
    emit("done")
    scale = bind("1", True)
    for k in (16, 8, 4, 2, 1):
        emit(f"if {den[-1]} * {scale} < {base >> k}")
        emit(f"{scale} = {scale} * {1 << k}")
        emit("end")
    emit(f"if {scale} != 1")
    for words in (den, z):
        carry = "0"
        for word in words:
            t = bind(f"{word} * {scale} + {carry}")
            emit(f"{word} = {t} % {base}")
            carry = bind(f"{t} / {base}")
    emit("end")

    # A strict leading-digit comparison proves P // B^2 < D.
    # Ties use the full two blocks. Descending shifts preserve the inputs.
    count = bind("2", True)
    emit(f"if ({z[-1]} | {z[-2]}) == 0")
    emit(f"if {z[-3]} < {den[-1]}")
    shift(z, 2)
    emit(f"{count} = 1")
    emit("end")
    emit("end")

    # z[4:] is the remainder R < D. Consume z[3] next. The low
    # end accumulates quotient digits, two per block, most significant first.
    loop("block", f"{bind(count)} limit 2")
    loop("digit", 2)
    q = bind(f"({z[-1]} * {base} + {z[-2]}) / {den[-1]}", True)
    emit(f"if {q} >= {base}")
    emit(f"{q} = {base-1}")
    emit("end")
    # Subtract q*D in place. The combined borrow is at most q, so
    # (B-1)*q + borrow fits a word. Bias the top digit by B.
    borrow = "0"
    for word, d in zip(z[3:-1], den, strict=True):
        if lower.fused_borrow:
            # 0 <= borrow <= q < B and d,w < B. Before subtraction
            # q <= (B-d)*q+w < B*(q+1) <= B^2. Split the saved value
            # once. Its high digit is the complement of the new borrow
            # relative to q, so the next iteration has the same bound.
            t = bind(f"({base} - {d}) * {q} + {word} - {borrow}")
            emit(f"{word} = {t} % {base}")
            borrow = bind(f"{q} - {t} / {base}")
            continue
        product = bind(f"{d} * {q} + {borrow}")
        diff = bind(f"{word} + {base} - ({product} % {base})")
        emit(f"{word} = {diff} % {base}")
        borrow = bind(f"{product} / {base} + 1 - {diff} / {base}")
    high = bind(f"{z[-1]} + {base} - {borrow}", True)

    # With D's leading digit >= B/2 the estimate never undershoots
    # and exceeds the true digit by at most two. Add back only on borrow.
    loop("addback", 2)
    emit(f"if {high} >= {base}")
    emit("break")
    emit("end")
    emit(f"{q} = {q} - 1")
    carry = "0"
    for word, d in zip(z[3:-1], den, strict=True):
        t = bind(f"{word} + {d} + {carry}")
        emit(f"{word} = {t} % {base}")
        carry = bind(f"{t} / {base}")
    emit(f"{high} = {high} + {carry}")
    emit("done")
    lower.guard(f"{high} == {base}")
    shift(z, 1, q)
    emit("done")
    emit("done")
    return tuple(bind(f"{z[i]} + {z[i+1]} * {base}") for i in (0, 2))
