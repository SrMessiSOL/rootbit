"""Send the browser's exact Wallet Standard transactions to the bundled escrow ELF."""
import argparse
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.clock import Clock
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.rent import Rent
from solders.system_program import ID as SYSTEM
from solders.token import ID as TOKEN
from solders.token.associated import get_associated_token_address
from solders.token.state import Mint, TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata


ATA = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
MINT, PAYEE, PROGRAM = [Pubkey.from_bytes(bytes([b]) * 32) for b in (83, 84, 91)]
ORDER, AMOUNT, EXPIRY = 1, 1_000_000, 217
LAMPORTS, SUPPLY = 10**9, AMOUNT + 31


def check(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: {actual!r} != {expected!r}")


def replay(rows, elf):
    check([r["action"] for r in rows], ["open", "pay", "close"], "browser lifecycle")
    # The runner supplies this fresh bank's blockhash to the mock RPC before signing.
    vm = LiteSVM().with_sigverify(True).with_blockhash_check(True)
    vm.set_rent(Rent(7000))
    vm.add_program(PROGRAM, elf)
    maker = Transaction.from_bytes(b64decode(rows[0]["wire"], validate=True)).message.account_keys[0]
    state, _ = Pubkey.find_program_address([b"escrow", bytes(maker), pack("<Q", ORDER)], PROGRAM)
    source, destination, custody = [get_associated_token_address(key, MINT, TOKEN)
                                    for key in (maker, PAYEE, state)]
    state_rent = vm.minimum_balance_for_rent_exemption(80)
    token_rent = vm.minimum_balance_for_rent_exemption(165)

    def token(owner, amount):
        data = bytes(TokenAccount(MINT, owner, amount, None, TokenAccountState.Initialized, None, 0))
        return Account(token_rent, data, TOKEN)

    def create(address, size, rent, owner):
        return SYSTEM, [maker, address], pack("<IQQ", 0, rent, size) + bytes(owner)

    mint = Account(10**8, bytes(Mint(None, SUPPLY, 6, True)), TOKEN)
    vm.set_account(MINT, mint)
    vm.set_account(maker, Account(LAMPORTS, b"", SYSTEM))
    vm.set_account(PAYEE, Account(LAMPORTS, b"", SYSTEM))
    vm.set_account(source, token(maker, SUPPLY))
    # Start with no destination ATA. The app must create it in the payment.
    fees, cases = 0, []
    for row in rows:
        action = row["action"]
        opening, paying, closing = action == "open", action == "pay", action == "close"
        slot = int(row["slot"])
        check(slot, 200, "test slot")
        vm.set_clock(Clock(slot, 0, 0, 0, slot))
        raw = b64decode(row["wire"], validate=True)
        tx = Transaction.from_bytes(raw)
        check(bytes(tx), raw, "unchanged browser bytes")
        tx.verify()
        message = tx.message
        keys = message.account_keys
        check(message.recent_blockhash, vm.latest_blockhash(), "browser blockhash")
        check((keys[0], len(tx.signatures), message.header.num_readonly_signed_accounts),
              (maker, 1, 0), "maker as only signer and fee payer")

        recipient = destination if paying else source
        account, owner = (custody, state) if opening else (recipient, PAYEE if paying else maker)
        linked = [maker, state, custody, recipient] + ([MINT, PAYEE, SYSTEM] if opening else []) + [TOKEN]
        tag = {"open": 0, "pay": 1, "close": 3}[action]
        expected = [(ATA, [maker, account, owner, MINT, SYSTEM, TOKEN], b"\x01"),
                    (PROGRAM, linked, pack("<BQQQ", tag, ORDER, 0 if closing else AMOUNT, EXPIRY))]
        actual = [(keys[ix.program_id_index], [keys[i] for i in ix.accounts], bytes(ix.data))
                  for ix in message.instructions]
        check(actual, expected, "ordered ATA and escrow instructions")
        names = {address for pid, accounts, _ in expected for address in [pid, *accounts]}
        check((len(keys), set(keys)), (len(names), names), "exact account set")
        writable = len(keys) - message.header.num_readonly_unsigned_accounts
        check(set(keys[:writable]), {maker, state, custody, recipient}, "writable privileges")

        result = vm.send_transaction(tx)
        if isinstance(result, FailedTransactionMetadata):
            raise ValueError((action, result.err(), result.meta().logs()))
        check(result.fee(), 5000, "fee")
        fees += result.fee()
        wanted = [] if closing else [
            (TOKEN, [MINT], pack("<BH", 21, 7)),
            create(account, 165, token_rent, TOKEN),
            (TOKEN, [account], b"\x16"),
            (TOKEN, [account, MINT], b"\x12" + bytes(owner)),
        ]
        if opening:
            escrow = [create(state, 80, state_rent, PROGRAM),
                      (TOKEN, [source, custody, maker], pack("<BQ", 3, AMOUNT))]
        else:
            escrow = [(TOKEN, [custody, recipient, state], pack("<BQ", 3, AMOUNT if paying else 0))]
            if closing:
                escrow.append((TOKEN, [custody, maker, state], b"\x09"))
        calls = []
        for group in result.inner_instructions():
            trace = []
            for item in group:
                check(item.stack_height(), 2, "CPI depth")
                ix = item.instruction()
                trace.append((keys[ix.program_id_index], [keys[i] for i in ix.accounts], bytes(ix.data)))
            calls.append(trace)
        check(calls, [wanted, escrow], "ordered CPI trace")

        remaining = AMOUNT if opening else 0
        data = bytes(custody) + bytes(PAYEE) + pack("<QQ", remaining, EXPIRY)
        locked = 0 if closing else state_rent + token_rent
        paid = 0 if opening else AMOUNT
        cash = LAMPORTS - fees - locked - (0 if opening else token_rent)
        for key, expected_account in {
            maker: Account(cash, b"", SYSTEM), PAYEE: Account(LAMPORTS, b"", SYSTEM),
            MINT: mint, source: token(maker, SUPPLY - AMOUNT),
            destination: None if opening else token(PAYEE, paid),
            state: None if closing else Account(state_rent, data, PROGRAM),
            custody: None if closing else token(state, remaining),
        }.items():
            check(vm.get_account(key), expected_account, f"{action} account {key}")
        cases.append(dict(action=action, slot=slot, signature=str(tx.signatures[0]),
                          transaction_sha256=sha256(raw).hexdigest(), fee=result.fee(),
                          compute_units=result.compute_units_consumed(), cpis=sum(map(len, calls)),
                          maker_lamports=cash, paid=str(paid), remaining=None if closing else str(remaining)))
        print("Browser", action, "verified", cases[-1]["transaction_sha256"])
    return dict(elf_sha256=sha256(elf).hexdigest(), program=str(PROGRAM), maker=str(maker),
                state=str(state), custody=str(custody), cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("wire", "elf", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    report = replay(json.loads(args.wire.read_bytes())["transactions"], args.elf.read_bytes())
    args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
