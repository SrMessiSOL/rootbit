from run_numbers import raw, build, execute, TYPES, bounds

for t in TYPES + ["u256", "i256"]:
    src = f"""program positions
checked integers
struct Holding balance:{t}
struct Ledger position:Holding
fn plus(x:{t},y:{t}) -> {t} = x + y
fn Holding.credit(self,y:{t}) -> {t} = plus(self.balance,y)
input index:u64 amount:{t}
account result signer mut owned book:Ledger amounts:{t}[2]
result.book.position.balance = result.book.position.credit(amount)
result.amounts[index] = plus(result.amounts[index],amount)
accept
"""
    binary, _ = build(src)
    for i, x in [(0, 1), (1, 2), (2, 1), (0, bounds(t)[1])]:
        old = "".join(raw(t, v) for v in [2, 3, 4])
        status, data, cu = execute(binary, raw("u64", i) + raw(t, x), old)
        if i == 2 or x > 2:
            assert status and data == old
        else:
            assert not status and data == "".join(
                raw(t, v) for v in [2 + x, 3 + (i == 0) * x, 4 + (i == 1) * x]
            ), (t, data)
    print(t, len(binary))
