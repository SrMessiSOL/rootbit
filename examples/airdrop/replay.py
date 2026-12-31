"""Signed, deterministic distribution histories for an installed Rootbit Preview."""
from argparse import ArgumentParser
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.clock import Clock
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

# Public test seeds only. Never fund these addresses.
PAYER, MAKER, *PEOPLE = [Keypair.from_seed(bytes([i]) * 32) for i in range(141, 146)]
FEE_ACCOUNT, CREATOR = PAYER.pubkey(), MAKER.pubkey()
USERS = [k.pubkey() for k in PEOPLE]
PID, MINT = [Pubkey.from_bytes(bytes([i]) * 32) for i in (146, 147)]
ATA = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
SOURCE, *DEST = [get_associated_token_address(key, MINT, TOKEN) for key in (CREATOR, *USERS)]
START, END = 90, 121
ORDER, FIRST = (1 << 55) + 1, (1 << 54) + 3
TOTAL, SUPPLY, CASH = FIRST + 21, FIRST + 100, 10**9


def check(value, *message):
    if not value:
        raise AssertionError(message)


def instruction(program, keys, writable, signer, data):
    metas = [AccountMeta(k, k == signer, k in writable) for k in keys]
    return Instruction(program, data, metas)


def transfer(amount):
    return pack("<BQ", 3, amount)


class Drop:
    def __init__(self, image, order):
        self.vm = LiteSVM().with_transaction_history(0)
        self.vm.set_rent(Rent(7000))
        self.vm.add_program(PID, image)
        self.program = self.vm.get_account(PID)
        self.order = order
        self.state, _ = Pubkey.find_program_address([b"drop", bytes(CREATOR), pack("<Q", order)], PID)
        self.pool = get_associated_token_address(self.state, MINT, TOKEN)
        self.tickets = [Pubkey.find_program_address([b"grant", bytes(self.state), bytes(k)], PID)[0]
                        for k in USERS]
        self.token_rent, self.state_rent, self.ticket_rent = [
            self.vm.minimum_balance_for_rent_exemption(size) for size in (165, 64, 8)]
        self.fees = 0
        self.receipts = []
        for key, account in self.model(False, (None,) * 3, (0,) * 3, 0, False).items():
            if account is not None and key != PID:
                self.vm.set_account(key, account)

    def model(self, funded, grants, paid, gift, closed):
        """All expectations come from explicit grants and payouts, never VM reads."""
        def token(owner, amount):
            raw = bytes(TokenAccount(MINT, owner, amount, None, TokenAccountState.Initialized, None, 0))
            return Account(self.token_rent, raw, TOKEN)

        live = funded and not closed
        remaining = TOTAL - sum(paid) if live else 0
        available = remaining - sum(g or 0 for g in grants) if live else 0
        check(0 <= available <= remaining, "unbacked grant")
        held = remaining + gift if live else 0
        rent = funded * self.state_rent + live * self.token_rent
        rent += sum(g is not None for g in grants) * self.ticket_rent
        data = bytes(self.pool) + pack("<QQQQ", remaining, available, END, int(closed))
        expected = {
            PID: self.program,
            FEE_ACCOUNT: Account(CASH - self.fees, b"", SYSTEM),
            CREATOR: Account(CASH - rent, b"", SYSTEM),
            MINT: Account(10**8, bytes(Mint(None, SUPPLY, 6, True)), TOKEN),
            self.state: Account(self.state_rent, data, PID) if funded else None,
            self.pool: token(self.state, held) if live else None,
            SOURCE: token(CREATOR, SUPPLY - sum(paid) - held),
        }
        for i, user in enumerate(USERS):
            expected[user] = Account(CASH, b"", SYSTEM)
            expected[DEST[i]] = token(user, paid[i])
            grant = grants[i]
            expected[self.tickets[i]] = None if grant is None else Account(
                self.ticket_rent, pack("<Q", grant), PID)
        return expected

    def call(self, route, amount=0, user=0, *, until=END, signature=True,
             wallet=None, ticket=None, order=None, sweep=0):
        state, pool, who = self.state, self.pool, USERS[user]
        receipt = self.tickets[user if ticket is None else ticket]
        dst = wallet or (DEST[user] if route == "claim" else SOURCE)
        # Independent wire format. Each row gives its exact expected CPI trace
        # for a successful instruction, or for a failing call inside SPL.
        signer = CREATOR
        if route == "ata":
            keys = [CREATOR, pool, state, MINT, SYSTEM, TOKEN]
            step = instruction(ATA, keys, [CREATOR, pool], CREATOR, b"\x01")
            calls = [(TOKEN, [MINT], pack("<BH", 21, 7)),
                     (SYSTEM, [CREATOR, pool], pack("<IQQ", 0, self.token_rent, 165) + bytes(TOKEN)),
                     (TOKEN, [pool], b"\x16"), (TOKEN, [pool, MINT], b"\x12" + bytes(state))]
            return step, calls
        if route == "gift":
            return instruction(TOKEN, [SOURCE, pool, CREATOR], [SOURCE, pool],
                               CREATOR, transfer(amount)), []
        if route == "fund":
            tag, keys, writable = 0, [CREATOR, state, pool, dst, MINT, SYSTEM, TOKEN], [CREATOR, state, pool, dst]
            calls = [(SYSTEM, [CREATOR, state], pack("<IQQ", 0, self.state_rent, 64) + bytes(PID)),
                     (TOKEN, [dst, pool, CREATOR], transfer(amount))]
        elif route == "allocate":
            tag, keys, writable = 1, [CREATOR, state, who, receipt, SYSTEM], [CREATOR, state, receipt]
            calls = [(SYSTEM, [CREATOR, receipt], pack("<IQQ", 0, self.ticket_rent, 8) + bytes(PID))]
        elif route == "claim":
            tag, keys, writable = 2, [CREATOR, state, who, receipt, pool, dst, TOKEN], [state, receipt, pool, dst]
            signer = who
            calls = [(TOKEN, [pool, dst, state], transfer(amount))]
        elif route == "settle":
            tag, keys, writable = 3, [CREATOR, state, pool, dst, TOKEN], [CREATOR, state, pool, dst]
            calls = [(TOKEN, [pool, dst, state], transfer(sweep)),
                     (TOKEN, [pool, CREATOR, state], b"\x09")]
        elif route == "retire":
            tag, keys, writable = 4, [CREATOR, state, who, receipt], [CREATOR, receipt]
            calls = []
        else:
            raise ValueError(route)
        data = pack("<BQQQ", tag, self.order if order is None else order, amount, until)
        return instruction(PID, keys, writable, signer if signature else None, data), calls

    def send(self, label, *steps, slot=START, error=None, funded=True, grants=(None, None, None),
             paid=(0, 0, 0), gift=0, closed=False):
        keys = [PAYER]
        for key in [MAKER, *PEOPLE]:
            if any(a.pubkey == key.pubkey() and a.is_signer for step, _ in steps for a in step.accounts):
                keys.append(key)
        self.vm.set_clock(Clock(slot, 0, 0, 0, slot))
        tx = Transaction.new_signed_with_payer([s for s, _ in steps], FEE_ACCOUNT, keys,
                                               self.vm.latest_blockhash())
        tx.verify()
        result = self.vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        meta = result.meta() if failed else result
        index = None if error is None else len(steps) - 1
        expected = None if index is None else TransactionErrorInstructionError(index, InstructionErrorCustom(error))
        observed = result.err() if failed else None
        check(observed == expected, label, observed, expected, meta.logs())
        check(meta.fee() == len(keys) * 5000 and meta.compute_units_consumed() > 0, label, "fee or CU")
        self.fees += meta.fee()
        trace = []
        addresses = tx.message.account_keys
        for i, group in enumerate(meta.inner_instructions()):
            for call in group:
                inner = call.instruction()
                trace.append((i, call.stack_height(), addresses[inner.program_id_index],
                              [addresses[k] for k in inner.accounts], bytes(inner.data)))
        wanted = [(i, 2, *entry) for i, (_, calls) in enumerate(steps)
                  if i != index or error == 1 for entry in calls]
        check(trace == wanted, label, trace, wanted)
        for key, account in self.model(funded, grants, paid, gift, closed).items():
            actual = self.vm.get_account(key)
            check(account == actual, label, key, "unexpected account", actual, account)
        balances = [int.from_bytes(a.data[64:72], "little") if a else 0
                    for a in map(self.vm.get_account, (SOURCE, self.pool, *DEST))]
        check(sum(balances) == SUPPLY, label, "token conservation")
        self.receipts.append(dict(label=label, slot=slot, tx_sha256=sha256(bytes(tx)).hexdigest(),
                                  error=error, failed_instruction=index, fee=meta.fee(), cpis=len(trace),
                                  cu=meta.compute_units_consumed(), balances=list(map(str, balances)),
                                  grants=[None if g is None else str(g) for g in grants], closed=closed))
        print(f"{label} | status {error or 0} | pool {balances[1]} | {len(trace)} CPIs")


def exercise(image):
    bank = Drop(image, ORDER)
    call, send = bank.call, bank.send
    ata, fund = call("ata"), call("fund", TOTAL)
    alice, bob = call("allocate", FIRST), call("allocate", 17, 1)
    claim, other = call("claim", FIRST), call("claim", 17, 1)
    both, paid = (FIRST, 17, None), (FIRST, 0, 0)
    partial = dict(grants=(0, 17, None), paid=paid)
    send("zero funding", ata, call("fund"), error=7302, funded=False)
    send("expired campaign", ata, call("fund", TOTAL, until=START), error=7303, funded=False)
    send("failed SPL funding rolls back both accounts", ata, call("fund", SUPPLY + 1), error=1, funded=False)
    send("deposit", ata, fund)
    send("duplicate funding", fund, error=6)
    send("unsigned allocation", call("allocate", FIRST, signature=False), error=3)
    send("zero allocation", call("allocate"), error=7302)
    send("over budget rolls back the first ticket", alice, call("allocate", 22, 1), error=7304)
    send("two allocations", alice, bob, grants=both)
    send("duplicate allocation", alice, error=6, grants=both)
    send("wrong campaign", call("claim", FIRST, order=ORDER+1), error=10, grants=both)
    send("substituted ticket", call("claim", FIRST, ticket=1), error=10, grants=both)
    send("missing signature", call("claim", FIRST, signature=False), error=3, grants=both)
    send("altered deadline", call("claim", FIRST, until=END+1), error=7301, grants=both)
    send("partial payout", call("claim", FIRST-1), error=7306, grants=both)
    send("redirected payout", call("claim", FIRST, wallet=DEST[1]), error=7308, grants=both)
    send("duplicate rolls back first transfer", claim, claim, error=7305, grants=both)
    send("early settlement", call("settle"), error=7303, grants=both)
    send("claim before deadline", claim, slot=END-1, **partial)
    send("repeat claim", claim, error=7305, slot=END-1, **partial)
    send("cannot reallocate", call("allocate", 1), error=6, slot=END-1, **partial)
    send("early ticket cleanup", call("retire"), error=7307, slot=END-1, **partial)
    send("claim at deadline", other, error=7303, slot=END, **partial)
    send("allocation at deadline", call("allocate", 4, 2), error=7303, slot=END, **partial)
    send("unsigned settlement", call("settle", signature=False), error=3, slot=END, **partial)
    send("redirected settlement", call("settle", wallet=DEST[1]), error=7308, slot=END, **partial)
    send("unsolicited tokens", call("gift", 7), gift=7, slot=END, **partial)
    send("refund 17 unclaimed + 4 unassigned + 7 gift", call("settle", sweep=28),
         closed=True, slot=END, **partial)
    send("retire paid and expired tickets", call("retire"), call("retire", user=1),
         closed=True, paid=paid, slot=END+1)
    send("closed campaign rejects new grants", call("allocate", 1), error=7307,
         closed=True, paid=paid, slot=END+1)
    send("cannot reopen the same campaign", ata, fund, error=6, closed=True, paid=paid, slot=END+1)

    second = Drop(image, ORDER+1)
    call, send = second.call, second.send
    send("new campaign", call("ata"), call("fund", TOTAL))
    send("allocate all", call("allocate", FIRST), call("allocate", 21, 1), grants=(FIRST, 21, None))
    done = dict(grants=(0, 0, None), paid=(FIRST, 21, 0))
    send("independent claims in reverse order", call("claim", 21, 1), call("claim", FIRST), **done)
    send("close empty custody", call("settle"), closed=True, slot=END, **done)
    return {str(b.order): b.receipts for b in (bank, second)}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent / "build"
    image = (root / "program.so").read_bytes()
    info = json.loads((root / "manifest.json").read_bytes())
    digest = sha256(image).hexdigest()
    check(info["profile"] == "experimental" and info["elf_sha256"] == digest, "unexpected build")
    check([r["tag"] for r in info["handlers"]] == list(range(5)), "selector drift")
    histories = exercise(image)
    rows = [row for history in histories.values() for row in history]
    successes = sum(r["error"] is None for r in rows)
    report = dict(profile=info["profile"], elf_sha256=digest, elf_bytes=len(image), program=str(PID),
                  solders=version("solders"), supply=str(SUPPLY), histories=histories,
                  accepted=successes, rejected=len(rows)-successes)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
        output.write("\n")
    print(f"Distributor {digest} | {len(rows)} signed transactions | {successes} accepted")


if __name__ == "__main__":
    main()
