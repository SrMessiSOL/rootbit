"""Independent signed custody lifecycles in LiteSVM. No compiler or generated ABI imports."""
from dataclasses import dataclass
from hashlib import sha256
from struct import pack

from solders.account import Account
from solders.clock import Clock
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.rent import Rent
from solders.system_program import ID as SYSTEM
from solders.token import ID as TOKEN
from solders.token.associated import get_associated_token_address
from solders.token.state import Mint, TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

ATA = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
# Public deterministic fixtures. The transaction payer never controls the tokens.
SEEDS = (81, 82)
PAYER, MAKER = [Keypair.from_seed(bytes([seed]) * 32).pubkey() for seed in SEEDS]
MINT, PAYEE, SPARE = [Pubkey.from_bytes(bytes([n]) * 32) for n in (83, 84, 85)]
SOURCE, DEST = [get_associated_token_address(key, MINT, TOKEN) for key in (MAKER, PAYEE)]
TAGS = {"open": 0, "pay": 1, "refund": 2, "close": 3}
START, END = 200, 217
ORDER, TOTAL = (1 << 55) + 19, (1 << 60) + 7
SUPPLY, CASH = TOTAL + 31, 10**9


def check(ok, *details):
    if not ok:
        raise AssertionError(details)


def ix(pid, route, accounts, data, fields, writable, signer=None):
    keys = [dict(pubkey=str(key), isSigner=role == signer, isWritable=role in writable)
            for role, key in accounts.items()]
    return dict(programId=str(pid), route=route, fields=fields, data=data.hex(), keys=keys,
                accounts={role: str(key) for role, key in accounts.items()})


def signed(request, sign):
    if sign is None:
        instructions = [
            Instruction(Pubkey.from_string(step["programId"]), bytes.fromhex(step["data"]),
                        [AccountMeta(Pubkey.from_string(k["pubkey"]), k["isSigner"], k["isWritable"])
                         for k in step["keys"]]) for step in request["instructions"]]
        keys = [Keypair.from_seed(bytes([item["seed"]]) * 32) for item in request["signers"]]
        tx = Transaction.new_signed_with_payer(instructions, PAYER, keys, Hash.from_string(request["blockhash"]))
    else:
        tx = Transaction.from_bytes(sign(request))
    tx.verify()
    message = tx.message
    check(message.account_keys[0] == PAYER and str(message.recent_blockhash) == request["blockhash"],
          "unexpected payer or blockhash")
    check(len(tx.signatures) == len(request["signers"]), "unexpected signer count")
    for compiled, step in zip(message.instructions, request["instructions"], strict=True):
        check(str(message.account_keys[compiled.program_id_index]) == step["programId"] and
              [str(message.account_keys[i]) for i in compiled.accounts] == [k["pubkey"] for k in step["keys"]]
              and bytes(compiled.data).hex() == step["data"], "signed instruction changed")
    return tx


@dataclass(frozen=True)
class Ledger:
    remaining: int | None = None
    paid: int = 0
    surplus: int = 0

    @property
    def held(self):
        return (self.remaining or 0) + self.surplus


class Bank:
    def __init__(self, name, elf, sign, order=ORDER):
        self.name, self.order, self.sign = name, order, sign
        self.pid = Pubkey.from_bytes(bytes([{"escrow": 91, "vault": 92, "vesting": 93}[name]]) * 32)
        seeds = [name.encode(), bytes(MAKER), pack("<Q", order)]
        self.state, _ = Pubkey.find_program_address(seeds, self.pid)
        self.custody = get_associated_token_address(self.state, MINT, TOKEN)
        # Repeated signed instructions must reach the program's own state checks.
        self.vm = LiteSVM().with_transaction_history(0)
        self.vm.set_rent(Rent(7000))
        self.vm.add_program(self.pid, elf)
        self.size = {"escrow": 80, "vault": 40, "vesting": 96}[name]
        self.state_rent = self.vm.minimum_balance_for_rent_exemption(self.size)
        self.ata_rent = self.vm.minimum_balance_for_rent_exemption(165)
        self.ledger, self.fees, self.cases = Ledger(), 0, []
        for key, account in self.accounts().items():
            if account is not None:
                self.vm.set_account(key, account)

    def accounts(self):
        """Model all mutable accounts and the mint, including exact rent and owner."""
        position = self.ledger
        live = position.remaining is not None
        rent = self.state_rent + self.ata_rent if live else 0

        def token(owner, amount):
            raw = bytes(TokenAccount(MINT, owner, amount, None, TokenAccountState.Initialized, None, 0))
            return Account(self.ata_rent, raw, TOKEN)

        state = None
        if live:
            data = bytes(self.custody)
            if self.name != "vault":
                data += bytes(PAYEE)
            data += pack("<Q", position.remaining)
            if self.name != "vault":
                data += pack("<Q", END)
            if self.name == "vesting":
                data += pack("<QQ", START, TOTAL)
            check(len(data) == self.size, "wrong state layout")
            state = Account(self.state_rent, data, self.pid)
        return {
            PAYER: Account(CASH - self.fees, b"", SYSTEM),
            MAKER: Account(CASH - rent, b"", SYSTEM),
            PAYEE: Account(CASH, b"", SYSTEM),
            MINT: Account(10**8, bytes(Mint(None, SUPPLY, 6, True)), TOKEN),
            SOURCE: token(MAKER, SUPPLY - position.paid - position.held),
            DEST: token(PAYEE, position.paid),
            SPARE: token(self.state, 0),
            self.state: state, self.custody: token(self.state, position.held) if live else None,
        }

    def create(self):
        roles = dict(payer=MAKER, ata=self.custody, owner=self.state, mint=MINT, system=SYSTEM, token=TOKEN)
        return ix(ATA, "create_ata", roles, b"\x01", {}, ("payer", "ata"), "payer")

    def donate(self, amount):
        roles = dict(wallet=SOURCE, custody=self.custody, maker=MAKER)
        return ix(TOKEN, "donate", roles, pack("<BQ", 3, amount), dict(amount=str(amount)),
                  ("wallet", "custody"), "maker")

    def call(self, route, amount=TOTAL, *, until=END, wallet=None, custody=None, unsigned=False, order=None):
        public = self.name == "vesting" and route == "pay"
        beneficiary = self.name != "vault" and route == "pay"
        roles = dict(maker=MAKER, state=self.state, custody=custody or self.custody,
                     wallet=wallet or (DEST if beneficiary else SOURCE))
        if route == "open":
            roles["mint"] = MINT
            if self.name != "vault":
                roles["payee"] = PAYEE
            roles["system"] = SYSTEM
        roles["spl"] = TOKEN
        mutable = {"state", "custody", "wallet"}
        if route in ("open", "close"):
            mutable.add("maker")
        tag, number = TAGS[route], self.order if order is None else order
        data = pack("<BQQ", tag, number, amount)
        fields = dict(tag=tag, id=str(number), amount=str(amount))
        if self.name != "vault":
            fields["until"] = str(until)
            data += pack("<Q", until)
        # Bad derivations or privileges deliberately bypass the typed client.
        raw = unsigned or custody is not None or order is not None
        return ix(self.pid, None if raw else route, roles, data, fields, mutable,
                  None if public or unsigned else "maker")

    def effects(self, step, slot):
        """Expected account transition and inner instructions for one admitted call."""
        current = self.ledger
        route = step["route"]
        if route == "create_ata":
            if current.remaining is not None:
                return current, []
            return current, [
                (TOKEN, [MINT], pack("<BH", 21, 7)),
                (SYSTEM, [MAKER, self.custody], pack("<IQQ", 0, self.ata_rent, 165) + bytes(TOKEN)),
                (TOKEN, [self.custody], b"\x16"),
                (TOKEN, [self.custody, MINT], b"\x12" + bytes(self.state)),
            ]
        amount = int(step["fields"]["amount"])
        if route == "open":
            return Ledger(amount), [
                (SYSTEM, [MAKER, self.state], pack("<IQQ", 0, self.state_rent, self.size) + bytes(self.pid)),
                (TOKEN, [SOURCE, self.custody, MAKER], pack("<BQ", 3, amount)),
            ]
        if route == "donate":
            return Ledger(current.remaining, current.paid, current.surplus + amount), []
        if route == "close":
            check(current.remaining == 0, "premature close")
            return Ledger(paid=current.paid), [
                (TOKEN, [self.custody, SOURCE, self.state], pack("<BQ", 3, current.surplus)),
                (TOKEN, [self.custody, MAKER, self.state], b"\x09"),
            ]
        if self.name == "vesting":
            vested = min(TOTAL, TOTAL * (slot - START) // (END - START))
            amount = vested - current.paid
        check(0 < amount <= current.remaining, "invalid payout in fixture")
        recipient = DEST if route == "pay" and self.name != "vault" else SOURCE
        paid = current.paid + (amount if recipient == DEST else 0)
        return Ledger(current.remaining - amount, paid, current.surplus), [
            (TOKEN, [self.custody, recipient, self.state], pack("<BQ", 3, amount)),
        ]

    def send(self, label, *steps, slot=START, error=None):
        self.vm.set_clock(Clock(slot, 0, 0, 0, slot))
        needs_maker = any(k["isSigner"] for step in steps for k in step["keys"])
        signers = [dict(pubkey=str(key), seed=seed) for key, seed in zip((PAYER, MAKER), SEEDS)
                   if key == PAYER or needs_maker]
        request = dict(program=self.name, programId=str(self.pid), case=label, mint=str(MINT),
                       instructions=list(steps), payer=str(PAYER), signers=signers,
                       blockhash=str(self.vm.latest_blockhash()))
        tx = signed(request, self.sign)
        result = self.vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        meta = result.meta() if failed else result
        index = len(steps) - 1 if error is not None else None
        expected = None if index is None else TransactionErrorInstructionError(index, InstructionErrorCustom(error))
        actual = result.err() if failed else None
        check(actual == expected, self.name, label, actual, expected, meta.logs())
        check(meta.fee() == 5000 * len(signers) and meta.compute_units_consumed() > 0, label, "fee or CU")
        self.fees += meta.fee()

        before, wanted = self.ledger, []
        for i, step in enumerate(steps):
            # Insufficient funds fails inside SPL after both accounts were created.
            if i == index and not (step["route"] == "open" and error == 1):
                break
            self.ledger, calls = self.effects(step, slot)
            wanted.extend((i, 2, pid, keys, data) for pid, keys, data in calls)
        if failed:
            self.ledger = before
        keys = tx.message.account_keys
        trace = []
        for i, group in enumerate(meta.inner_instructions()):
            for item in group:
                inner = item.instruction()
                trace.append((i, item.stack_height(), keys[inner.program_id_index],
                              [keys[k] for k in inner.accounts], bytes(inner.data)))
        check(trace == wanted, self.name, label, "CPI trace", trace, wanted)
        for key, account in self.accounts().items():
            actual = self.vm.get_account(key)
            check(actual == account, self.name, label, key, actual, account)
        balances = [int.from_bytes(a.data[64:72], "little") if a else 0
                    for a in map(self.vm.get_account, (SOURCE, DEST, self.custody, SPARE))]
        check(sum(balances) == SUPPLY, label, "token conservation")
        state = self.vm.get_account(self.state)
        self.cases.append(dict(label=label, slot=slot, instructions=len(steps), error=error, error_index=index,
                               tx_sha256=sha256(bytes(tx)).hexdigest(), cu=meta.compute_units_consumed(),
                               fee=meta.fee(), cpis=len(trace), balances=list(map(str, balances)),
                               remaining=str(self.ledger.remaining) if state else None,
                               state_sha256=sha256(state.data).hexdigest() if state else None,
                               maker_lamports=self.vm.get_balance(MAKER)))


def exercise(bank):
    call, send = bank.call, bank.send
    create, opening = bank.create(), call("open")
    pay, close = call("pay"), call("close", 0)
    send("zero deposit", create, call("open", 0), error=7002)
    if bank.name != "vault":
        send("expiry at creation", create, call("open", until=START), error=7003)
    send("rollback ATA and state on insufficient funds", create, call("open", SUPPLY + 1), error=1)
    send("create ATA and fund", create, opening)
    send("idempotent ATA and duplicate open", create, opening, error=6)

    # Malformed ABI requests deliberately bypass generated input encoders.
    for label, data in (("short payload", pay["data"][:-2]), ("long payload", pay["data"] + "00"),
                        ("unknown selector", "ff" + pay["data"][2:]), ("empty payload", "")):
        send(label, dict(pay, route=None, data=data), error=8)
    send("missing SPL program", dict(pay, route=None, keys=pay["keys"][:-1]), error=1)
    send("wrong state seed", call("pay", order=ORDER + 7), error=10)
    send("substitute token account", call("pay", custody=SPARE), error=13)
    wrong = DEST if bank.name == "vault" else SOURCE
    send("wrong recipient", call("pay", wallet=wrong), error=13)
    send("zero payout", call("pay", 0), error=7002)
    send("above principal", call("pay", TOTAL + 1), error=7002 if bank.name == "vesting" else 7004)
    if bank.name != "vesting":
        send("missing maker signature", call("pay", unsigned=True), error=3)
    if bank.name != "vault":
        send("altered deadline", call("pay", until=END + 1), error=7001)
    send("premature close", close, error=7004)

    if bank.name == "escrow":
        send("partial release", call("pay", TOTAL - 1), error=7004)
        send("early refund", call("refund"), slot=END - 1, error=7003)
        send("double payment rolls back", pay, pay, slot=END - 1, error=7004)
        send("bad close rolls back payout", pay, call("close", 0, wallet=DEST), slot=END - 1, error=13)
        send("pay one slot before expiry", pay, slot=END - 1)
        send("replay payout", pay, slot=END - 1, error=7004)
    elif bank.name == "vault":
        send("overdraw rolls back", call("pay", 5), pay, error=7004)
        send("partial withdrawal", call("pay", 5))
        send("overdraw remaining", pay, error=7004)
        send("withdraw remaining", call("pay", TOTAL - 5))
        send("replay withdrawal", call("pay", TOTAL - 5), error=7004)
    else:
        send("no vesting at start", pay, error=7004)
        send("double claim rolls back", pay, pay, slot=START + 5, error=7004)
        send("third party claims floor", pay, slot=START + 5)
        send("same-slot replay", pay, slot=START + 5, error=7004)
        send("wide product claim", pay, slot=END - 1)
        send("final claim at expiry", pay, slot=END)
        send("late replay", pay, slot=END + 1, error=7004)

    send("unsigned close", call("close", 0, unsigned=True), slot=END + 1, error=3)
    send("nonzero close", call("close", 1), slot=END + 1, error=7002)
    send("redirect close", call("close", 0, wallet=DEST), slot=END + 1, error=13)
    send("unsolicited SPL transfer", bank.donate(7), slot=END + 1)
    send("sweep surplus and reclaim both rents", close, slot=END + 1)
    send("replay close", close, slot=END + 1, error=6)


def run(name: str, elf: bytes, sign=None) -> dict:
    """Run real signed instructions. An optional sign(request) returns legacy transaction bytes."""
    bank = Bank(name, elf, sign)
    exercise(bank)
    cases = bank.cases
    if name == "escrow":
        # Start a separate order and check the other side of the same deadline.
        second = Bank(name, elf, sign, ORDER + 1)
        refund = second.call("refund")
        second.send("fund second order", second.create(), second.call("open"))
        second.send("release at expiry", second.call("pay"), slot=END, error=7003)
        second.send("unsigned refund", second.call("refund", unsigned=True), slot=END, error=3)
        second.send("redirect refund", second.call("refund", wallet=DEST), slot=END, error=13)
        second.send("refund at expiry", refund, slot=END)
        second.send("replay refund", refund, slot=END, error=7004)
        second.send("close empty ATA", second.call("close", 0), slot=END)
        cases.extend(second.cases)
        third = Bank(name, elf, sign, ORDER + 2)
        third.send("fund third order", third.create(), third.call("open"))
        third.send("atomic settlement and close", third.call("pay"), third.call("close", 0), slot=END - 1)
        cases.extend(third.cases)
    accepted = sum(row["error"] is None for row in cases)
    return dict(name=name, cases=cases, accepted=accepted, rejected=len(cases) - accepted,
                cu=sum(row["cu"] for row in cases), state_rent=bank.state_rent,
                ata_rent=bank.ata_rent, supply=str(SUPPLY))
