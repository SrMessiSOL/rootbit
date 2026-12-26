"""Source assembly for the classic-token SPL v1 interface. No compiler switches."""

from pathlib import Path

root = Path(__file__).parent
spl = 'callee spl "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"'
mint = "flag:u32 ownerkey:pubkey supply:u64 decimals:u8 live:u8 freeze:u32 freezer:pubkey"
state = (
    (root / "pool_state.inc")
    .read_text()
    .splitlines()[0]
    .replace("params:pubkey", "parameter:u64 p1:u64 p2:u64 p3:u64")
)
fees = "tn td onum od wn wd hn hd".split()
fields = " ".join(f"{k}:u64" for k in fees) + " curve:u8 parameter:u64 p1:u64 p2:u64 p3:u64"


def init():
    return (
        f"""program initialize
checked integers
input op:u8 {fields}
{state.replace("pool owned", "pool mut owned")}
account authority
account left token
account right token
account mint mut {mint}
account fee token
account shares mut token
{spl}
pda authority = [pool.key]
require op == 0
require pool.version == 0 else 1000
require left.authority == authority.key
require right.authority == authority.key
require left.mint != right.mint
require left.delegate_option == 0
require right.delegate_option == 0
require left.close_authority_option == 0
require right.close_authority_option == 0
require fee.authority != authority.key
require shares.authority != authority.key
require mint.owner == spl.key
require mint.flag == 1
require mint.live == 1
require mint.ownerkey == authority.key
require mint.supply == 0
require mint.freeze == 0 else 18
require shares.mint == mint.key
require fee.mint == mint.key
require left.balance > 0
require curve <= 2 else 25
if curve == 0
    require right.balance > 0
else
    require parameter > 0 else 26
end
"""
        + "".join(
            f"if {a} > 0\n    require {a} < {b} else 23\nend\n"
            for a, b in zip(fees[::2], fees[1::2])
        )
        + """pool.version = 1
pool.initialized = 1
pool.bump = bump_of(authority)
pool.tokenprogram = spl.key
pool.a = left.key
pool.b = right.key
pool.ma = left.mint
pool.mb = right.mint
pool.lp = mint.key
pool.fee = fee.key
"""
        + "".join(f"pool.{k} = {k}\n" for k in fees + ["curve", "parameter"])
        + """if curve == 0
    pool.parameter = 0
end
pool.p1 = 0
pool.p2 = 0
pool.p3 = 0
invoke(spl,[write(mint),write(shares),sign(authority)],[u8(7),u64(1000000000)])
accept
"""
    )


charge = (root / "settle_swap.root").read_text().split("fn charge", 1)[1].split("endfn")[0]
charge = "fn charge" + charge + "endfn\n"
charge = charge.replace("if n > 0", "if q > 0\n    if n > 0").replace(
    "return cost", "end\n    return cost"
)
precise = """fn convert(quantity:u64, reserve:u64, supply:u64, mode:u8) -> u64
    let ratio:u128 = u128(quantity) * 1000000000000 / u128(reserve)
    var base:u128 = 1000000000000
    if mode == 4
        base = base + ratio
    else
        if ratio > base
            base = 0
        else
            base = base - ratio
        end
    end
    var guess:u128 = (base + 1000000000000) / 2
    var doneflag:u8 = 0
    if base == 0
        guess = 0
        doneflag = 1
    end
    for iter in 0..40
        if doneflag == 0
            let term:u128 = (base * 1000000000000 + 500000000000) / guess
            let next:u128 = (guess + term) / 2
            if next < guess + 100
                if guess < next + 100
                    doneflag = 1
                end
            end
            guess = next
        end
    done
    require doneflag == 1 else 22
    var delta:u128 = 0
    if mode == 4
        delta = guess - 1000000000000
    else
        delta = 1000000000000 - guess
    end
    var units:u128 = delta * u128(supply)
    if mode == 5
        units = units + 999999999999
    end
    return u64(units / 1000000000000)
endfn
"""


def calls(n):
    return "".join(spl.replace("callee spl ", f"callee spl{i or ''} ") + "\n" for i in range(n))


def account(name):
    if name == "mint":
        return f"account mint mut {mint}"
    if name in ("ma", "mb", "currency"):
        return f"account {name} {mint}"
    return f"account {name} mut token"


def start(op, names, n, host=False):
    args = {
        1: "amount:u64 minimum:u64",
        2: "amount:u64 bounda:u64 boundb:u64",
        3: "amount:u64 bounda:u64 boundb:u64",
        4: "amount:u64 minimum:u64",
        5: "amount:u64 minimum:u64",
    }[op]
    return (
        "program handler\nchecked integers\n"
        + charge
        + (precise if op in (1, 4, 5) else "")
        + f"input op:u8 {args}\n"
        + state
        + "\naccount authority\naccount trader signer\n"
        + "\n".join(map(account, names.split()))
        + "\n"
        + calls(n)
        + ("account host mut token\n" if host else "")
        + f"""pda authority = [pool.key]
require op == {op}
require pool.version == 1
require pool.initialized == 1
require pool.bump == bump_of(authority)
require pool.tokenprogram == spl.key
require pool.curve <= 2 else 25
require mint.key == pool.lp
require mint.owner == spl.key
require mint.flag == 1
require mint.ownerkey == authority.key
require mint.live == 1
require mint.supply > 0
require left.authority == authority.key
require right.authority == authority.key
require amount > 0 else 20
"""
    )


def cpi(tag, x, y, who, amt, currency=None):
    if tag == 3:
        if not currency:
            currency = {
                "source": "ma",
                "right": "mb",
                "left": "ma",
                "usera": "ma",
                "userb": "mb",
                "shares": "mint",
                "user": "currency",
            }[x]
        return f"invoke(spl,[write({x}),read({currency}),write({y}),sign({who})],[u8(12),u64({amt}),u8({currency}.decimals)])\n"
    return f"invoke(spl,[write({x}),write({y}),sign({who})],[u8({tag}),u64({amt})])\n"


def swap(host):
    return (
        start(1, "source left right dest mint fee ma mb", 3, host)
        + """require source.mint == left.mint
require dest.mint == right.mint
require ma.key == left.mint
require mb.key == right.mint
require fee.key == pool.fee else 19
require fee.mint == mint.key
var reverse:u8 = 0
if left.key == pool.b
    reverse = 1
    require right.key == pool.a
else
    require left.key == pool.a
    require right.key == pool.b
end
let trade:u64 = charge(amount,pool.tn,pool.td)
let owner:u64 = charge(amount,pool.onum,pool.od)
require amount > trade else 20
require amount - trade > owner else 20
let net:u64 = amount - trade - owner
var take:u64 = net
var paid:u64 = 0
var reserve:u64 = left.balance
var target:u64 = right.balance
if pool.curve == 2
    if reverse == 1
        reserve = reserve + pool.parameter
    else
        target = target + pool.parameter
    end
end
if pool.curve == 1
    if reverse == 1
        paid = net * pool.parameter
    else
        paid = net / pool.parameter
        take = paid * pool.parameter
    end
else
    let k:u128 = u128(reserve) * u128(target)
    let denom:u128 = u128(reserve) + u128(net)
    let floor:u128 = k / denom
    require floor > 0 else 20
    var y:u128 = floor
    if k % denom > 0
        y = floor + 1
        var x:u128 = k / y
        if k % y > 0
            x = x + 1
        end
        take = u64(x - u128(reserve))
    end
    paid = target - u64(y)
end
require paid <= right.balance else 20
require paid > 0 else 20
require paid >= minimum else 16
let debit:u64 = take + owner + trade
require dest.balance <= 18446744073709551615 - paid else 22
require left.balance <= 18446744073709551615 - debit else 22
var units:u64 = 0
if owner > 0
    if pool.curve == 1
        var value:u128 = u128(owner)
        var combined:u128 = 0
        if reverse == 1
            value = value * u128(pool.parameter)
            combined = u128(left.balance + debit) * u128(pool.parameter) + u128(right.balance - paid)
        else
            combined = u128(left.balance + debit) + u128(right.balance - paid) * u128(pool.parameter)
        end
        units = u64(value * u128(mint.supply) / combined)
    else
        let shares:u64 = convert(owner,reserve + debit,mint.supply,1)
        units = shares
    end
end
"""
        + (
            """require host.mint == mint.key
let reward:u64 = charge(units,pool.hn,pool.hd)
let rest:u64 = units - reward
"""
            if host
            else "let rest:u64 = units\n"
        )
        + swap_legs(host)
    )


def swap_legs(host):
    first = cpi(3, "source", "left", "trader", "debit")
    last = cpi(3, "right", "dest", "authority", "paid")
    owner_leg = cpi(7, "mint", "fee", "authority", "rest")
    both = first + owner_leg + last
    if host:
        both = (
            "if reward > 0\n"
            + first
            + cpi(7, "mint", "host", "authority", "reward")
            + owner_leg
            + last
            + "else\n"
            + both
            + "end\n"
        )
    return "if owner > 0\n" + both + "else\n" + first + last + "end\naccept\n"


def taxed(legs):
    return (
        "if tax > 0\n" + cpi(3, "shares", "fee", "trader", "tax") + legs + "else\n" + legs + "end\n"
    )


def reserves():
    return """require left.key == pool.a
require right.key == pool.b
require left.mint == pool.ma
require right.mint == pool.mb
require shares.mint == mint.key
"""


def both(op):
    dep = op == 2
    names = (
        "usera userb left right mint shares ma mb"
        if dep
        else "mint shares left right usera userb fee ma mb"
    )
    return (
        start(op, names, 3)
        + reserves()
        + """require usera.mint == pool.ma
require userb.mint == pool.mb
require ma.key == pool.ma
require mb.key == pool.mb
"""
        + (
            """require pool.curve != 2 else 27
let q:u64 = amount
"""
            if dep
            else """require fee.key == pool.fee else 19
require fee.mint == pool.lp
let tax:u64 = charge(amount,pool.wn,pool.wd)
let q:u64 = amount - tax
"""
        )
        + """var x:u128 = u128(left.balance)
var y:u128 = u128(right.balance)
var price:u128 = 1
if pool.curve == 1
    price = u128(pool.parameter)
    x = (x + y * price) / 2
    y = x
end
if pool.curve == 2
    y = y + u128(pool.parameter)
end
let supply:u128 = u128(mint.supply)
let a:u128 = u128(q) * x
let b:u128 = u128(q) * y
var qa:u64 = u64(a / supply)
var qb:u64 = u64(b / price / supply)
require qa > 0 else 20
require qb > 0 else 20
"""
        + (
            """if a % supply > 0
    qa = qa + 1
end
if b % (price * supply) > 0
    qb = qb + 1
end
require qa <= bounda else 16
require qb <= boundb else 16
require left.balance <= 18446744073709551615 - qa else 22
require right.balance <= 18446744073709551615 - qb else 22
require mint.supply <= 18446744073709551615 - q else 22
"""
            + cpi(3, "usera", "left", "trader", "qa")
            + cpi(3, "userb", "right", "trader", "qb")
            + cpi(7, "mint", "shares", "authority", "q")
            if dep
            else """if qa > left.balance
    qa = left.balance
end
if qb > right.balance
    qb = right.balance
end
require qa >= bounda else 16
require qb >= boundb else 16
require usera.balance <= 18446744073709551615 - qa else 22
require userb.balance <= 18446744073709551615 - qb else 22
"""
            + taxed(
                cpi(8, "shares", "mint", "trader", "q")
                + cpi(3, "left", "usera", "authority", "qa")
                + cpi(3, "right", "userb", "authority", "qb")
            )
        )
        + "accept\n"
    )


def single(op):
    dep = op == 4
    names = (
        "user left right mint shares currency"
        if dep
        else "mint shares left right user fee currency"
    )
    body = (
        start(op, names, 2)
        + reserves()
        + """require user.mint == currency.key
var side:u8 = 0
var reserve:u64 = left.balance
if user.mint == pool.mb
    side = 1
    reserve = right.balance
    if pool.curve == 2
        reserve = reserve + pool.parameter
    end
else
    require user.mint == pool.ma
end
"""
    )
    body += (
        """require pool.curve != 2 else 27
var half:u64 = amount / 2
if half == 0
    half = 1
end
let trade:u64 = charge(half,pool.tn,pool.td)
let owner:u64 = charge(half,pool.onum,pool.od)
require amount > trade else 20
require amount - trade > owner else 20
let adjusted:u64 = amount - trade - owner
"""
        if dep
        else """require fee.key == pool.fee else 19
require fee.mint == mint.key
let half:u128 = (u128(amount) + 1) / 2
var top:u128 = u128(pool.tn)
var bottom:u128 = u128(pool.td)
if pool.onum > 0
    if top == 0
        top = u128(pool.onum)
        bottom = u128(pool.od)
    else
        top = top * u128(pool.od) + u128(pool.onum) * bottom
        bottom = bottom * u128(pool.od)
    end
end
var adjusted:u64 = amount
if top > 0
    let factor:u128 = bottom - top
    let before:u128 = (half * bottom + factor - 1) / factor
    adjusted = amount - u64(half) + u64(before)
end
"""
    )
    body += """var units:u64 = 0
if pool.curve == 1
    let value:u128 = u128(left.balance) + u128(right.balance) * u128(pool.parameter)
    var product:u128 = u128(adjusted) * u128(mint.supply)
    if side == 1
        product = product * u128(pool.parameter)
    end
    units = u64(product / value)
    if op == 5
        if product % value > 0
            units = units + 1
        end
    end
else
    let computed:u64 = convert(adjusted,reserve,mint.supply,op)
    units = computed
end
require units > 0 else 20
"""
    if dep:
        body += """require units >= minimum else 16
require mint.supply <= 18446744073709551615 - units else 22
require reserve <= 18446744073709551615 - amount else 22
"""

        def send(v):
            return cpi(3, "user", v, "trader", "amount") + cpi(
                7, "mint", "shares", "authority", "units"
            )
    else:
        body += """let tax:u64 = charge(units,pool.wn,pool.wd)
require units + tax <= minimum else 16
require user.balance <= 18446744073709551615 - amount else 22
"""

        def send(v):
            return taxed(
                cpi(8, "shares", "mint", "trader", "units")
                + cpi(3, v, "user", "authority", "amount", "currency")
            )

    return body + "if side == 0\n" + send("left") + "else\n" + send("right") + "end\naccept\n"


errors = {
    "instruction": 14,
    "pda.authority": 1,
    "alias": 9,
    "callee": 24,
    "size.mint": 11,
    "custom.1000": 0,
}


def routes():
    return [
        (0, init()),
        (1, swap(False)),
        (1, swap(True)),
        (2, both(2)),
        (3, both(3)),
        (4, single(4)),
        (5, single(5)),
    ]
