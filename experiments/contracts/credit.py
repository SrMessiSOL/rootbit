"""Revolving credit ledger. Pre-provisioned records, no token movements."""
from .actions import Access, Action, Param, Role, Struct, Function

Pool = Struct("Pool", (("admin", "pubkey"), ("cash", "u64"), ("bps", "u64")))
Line = Struct("Line", (("pool_key", "pubkey"), ("borrower", "pubkey"),
                       ("ceiling", "u64"), ("debt", "u64"), ("active", "u8")))
charge = Function("charge", (Param("principal", "u64"), Param("rate", "u64")),
                  "u64", "principal * rate / 10000")
pool = Role("pool", Access.WRITE, layout=Pool)
line = Role("line", Access.WRITE, layout=Line)
wallet = Role("wallet", Access.WRITE, layout="holder:pubkey balance:u64")
fees = Role("fees", Access.WRITE, layout="pool_key:pubkey balance:u64")
borrower = Role("borrower", signer=True)
admin = Role("admin", signer=True)
terms = Role("pool", layout=Pool)
amount = (Param("amount", "u64"),)

authorize = """
    require line.pool_key == pool.key else 220
    require pool.admin == admin.key else 221
"""
transact = """
    require line.pool_key == pool.key else 220
    require line.borrower == borrower.key else 222
    require wallet.holder == borrower.key else 223
    require line.active == 1 else 224
    require amount > 0 else 225
"""

actions = (
    Action("open", 1, (terms, line, admin), (Param("ceiling", "u64"),), authorize + """
        require line.active == 0 else 226
        require line.debt == 0 else 227
        require ceiling > 0 else 225
        require ceiling <= 1000000000000 else 228
        line.ceiling = ceiling
        line.active = 1"""),
    Action("draw", 2, (pool, line, wallet, fees, borrower), amount, transact + """
        require fees.pool_key == pool.key else 220
        require pool.bps <= 10000 else 229
        require amount <= line.ceiling - line.debt else 230
        pool.cash = pool.cash - amount
        line.debt = line.debt + amount
        let fee: u64 = charge(amount, pool.bps)
        fees.balance = fees.balance + fee
        wallet.balance = wallet.balance + (amount - fee)""", (charge,)),
    Action("repay", 3, (pool, line, wallet, borrower), amount, transact + """
        require amount <= line.debt else 231
        wallet.balance = wallet.balance - amount
        pool.cash = pool.cash + amount
        line.debt = line.debt - amount"""),
    Action("close", 4, (terms, line, admin), (), authorize + """
        require line.active == 1 else 224
        require line.debt == 0 else 227
        line.ceiling = 0
        line.active = 0"""),
)
