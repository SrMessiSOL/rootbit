"""Verify the original signed browser bytes against the compiled airdrop bundle."""
from base64 import b64decode
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validation import check, execute, f, load, set_slot

UNIT = 10**6
SCENARIOS = {"all": (620, [1, 0]), "partial": (375, [0]), "none": (1, [])}


def transaction(row, bank, steps, actor):
    raw = b64decode(row["wire"], validate=True)
    tx = f.Transaction.from_bytes(raw)
    check(bytes(tx) == raw, "wire bytes")
    tx.verify()
    msg = tx.message
    keys = msg.account_keys
    check(msg.recent_blockhash == bank.vm.latest_blockhash(), "practice lifetime")
    check(keys[:2] == [f.FEE_ACCOUNT, actor] and len(tx.signatures) == 2, "signatures")
    check(row["signer"] == str(actor), "wallet label")
    names = {f.FEE_ACCOUNT}
    writable = {f.FEE_ACCOUNT}
    expected = []
    for step, _ in steps:
        names.add(step.program_id)
        names.update(a.pubkey for a in step.accounts)
        writable.update(a.pubkey for a in step.accounts if a.is_writable)
        expected.append((step.program_id, [a.pubkey for a in step.accounts], bytes(step.data)))
    actual = [(keys[ix.program_id_index], [keys[i] for i in ix.accounts], bytes(ix.data))
              for ix in msg.instructions]
    check(actual == expected, "ordered instructions", actual, expected)
    check(len(names) == len(keys) and names == set(keys), "account set")
    header = msg.header
    check(header.num_required_signatures == 2, "signer count")
    signed_end = 2 - header.num_readonly_signed_accounts
    unsigned_end = len(keys) - header.num_readonly_unsigned_accounts
    check(set(keys[:signed_end] + keys[2:unsigned_end]) == writable, "writable accounts")
    return tx


def verify_case(name, data, image):
    bank = f.Drop(image, f.ORDER)
    first, order = SCENARIOS[name]
    split = [first, 1000 - first]
    amounts = [n * UNIT for n in split]
    check(data["split"] == split and data["id"] == str(f.ORDER), "split or u64 campaign ID")
    check(data["maker"] == str(f.CREATOR) and data["payees"] == list(map(str, f.USERS[:2])), "wallets")
    check(data["state"] == str(bank.state) and data["custody"] == str(bank.pool), "derived addresses")
    check(data["program"] == str(f.PID) and data["mint"] == str(f.MINT), "practice keys")
    expected = [("fund", None), ("allocate", None)] + [("claim", i) for i in order]
    expected += [("settle", None), ("retire", None)]
    paid = [0, 0, 0]
    grants = [None, None, None]
    call = bank.call
    rows = []
    for (action, index), row in zip(expected, data["receipts"], strict=True):
        closed = action in ("settle", "retire")
        slot = f.END if closed else f.START
        check(action == row["action"] and row["slot"] == slot, "action and slot")
        actor = f.CREATOR
        if action == "fund":
            steps = [call("ata"), call("fund", f.TOTAL)]
        elif action == "allocate":
            steps = [call("allocate", n, i) for i, n in enumerate(amounts)]
            grants[:2] = amounts
        elif action == "claim":
            actor = f.USERS[index]
            steps = [call("claim", amounts[index], index)]
            paid[index] = amounts[index]
            grants[index] = 0
        elif action == "settle":
            steps = [call("settle", sweep=f.TOTAL - sum(paid))]
        else:
            steps = [call("retire", user=i) for i in range(2)]
            grants[:2] = [None, None]
        tx = transaction(row, bank, steps, actor)
        control = None
        if action in ("claim", "settle"):
            # Keep the signed bytes fixed. At the other side of the deadline,
            # this valid request must fail before any SPL instruction.
            wrong = f.END if action == "claim" else f.END - 1
            set_slot(bank, wrong)
            before = [bank.vm.get_account(k) for k in tx.message.account_keys]
            failure = bank.vm.simulate_transaction(tx)
            check(isinstance(failure, f.FailedTransactionMetadata), "expected rejection")
            check(failure.err() == f.TransactionErrorInstructionError(0, f.InstructionErrorCustom(7303)),
                  "wrong deadline error")
            check(not any(failure.meta().inner_instructions()), "unexpected CPI")
            check(before == [bank.vm.get_account(k) for k in tx.message.account_keys], "simulation effects")
            control = dict(slot=wrong, instruction=0, error=7303)
        set_slot(bank, slot)
        measured = execute(bank, tx, steps)
        for key, account in bank.model(True, grants, paid, 0, closed).items():
            check(bank.vm.get_account(key) == account, name, action, key, "account mismatch")
        rows.append(dict(action=action, slot=slot, actor=str(actor), deadline_control=control,
                         paid_raw=sum(paid), **measured))
    check(data["paid"] == [n // UNIT for n in paid[:2]] and data["locked"] == 0, "projected balances")
    check(data["settled"] and data["retired"], "projected closure")
    print(name, len(rows), "signed transactions verified | paid", sum(paid), "| swept", f.TOTAL - sum(paid))
    return dict(transactions=rows, paid_raw=sum(paid), returned_raw=f.TOTAL - sum(paid))


def main(app):
    image, report = load(app)
    evidence = app / "evidence"
    data = json.loads((evidence / "browser-wire.json").read_bytes())
    check(set(data) == set(SCENARIOS), "practice paths")
    # This isolated process uses the example's independent account model with
    # a 1,000-token deposit instead of its original large-u64 stress amount.
    f.TOTAL = 1000 * UNIT
    report["cases"] = {name: verify_case(name, data[name], image) for name in SCENARIOS}
    (evidence / "browser-replay.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
