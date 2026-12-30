"""Lower exact u128 products with one checked floor division."""


def ratio(lower, x, y, d, extra=None):
    # A known factor supplies a cheap exact bound on the other operand.
    # A two-term denominator needs its original carry.
    if extra is None:
        for factor, variable in ((x, y), (y, x)):
            if factor.hi == "0" and factor.lo.isdecimal():
                return _scaled(lower, variable, int(factor.lo), d)
    return _full(lower, x, y, d, extra)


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


def _full(lower, x, y, d, extra):
    base = 1 << 32
    bind = lower.bind
    emit = lower.out.append

    def limbs(value):
        return [bind(f"{word} {op} {base}") for word in (value.lo, value.hi) for op in ("%", "/")]

    a, b, den = map(limbs, (x, y, d))
    if extra is None and y.hi == "0" and y.lo.isdecimal():
        b = b[:2]
    z = [bind("0", True) for _ in range(8)]
    # Each partial sum is bounded by (B-1)^2 + 2(B-1).
    for i, left in enumerate(a):
        carry = "0"
        for j, right in enumerate(b):
            tmp = bind(f"{left} * {right} + {z[i + j]} + {carry}")
            emit(f"{z[i + j]} = {tmp} % {base}")
            carry = bind(f"{tmp} / {base}")
        emit(f"{z[i + len(b)]} = {carry}")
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
