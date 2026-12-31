"""Direct measurements at three populations. Requires the GitHub Actions build."""
from collections import defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validation import check, execute, f, load, set_slot

CASH = 10**12
SEED = "rootbit/distribution/"
COUNTS = (100, 1000, 10000)


def summarize(rows):
    cu = sorted(row["cu"] for row in rows)
    n = len(cu)
    return dict(transactions=n, total_cu=sum(cu), min_cu=cu[0], max_cu=cu[-1],
                first_cu=rows[0]["cu"], last_cu=rows[-1]["cu"],
                p50_cu=cu[(n - 1) // 2], p95_cu=cu[(95 * n - 1) // 100],
                max_wire_bytes=max(row["size"] for row in rows),
                fees_lamports=sum(row["fee"] for row in rows),
                cpis=sum(row["cpis"] for row in rows))


def measure(image, count, output):
    bank = f.Drop(image, f.ORDER)
    state, pool, maker = bank.state, bank.pool, f.CREATOR
    get = bank.vm.get_account
    bank.vm.set_account(maker, f.Account(CASH, b"", f.SYSTEM))
    groups = defaultdict(list)
    slot = f.START
    set_slot(bank, slot)

    def send(action, signer, *steps, index=None, error=None):
        tx = f.Transaction.new_signed_with_payer([step for step, _ in steps], f.FEE_ACCOUNT,
                                                  [f.PAYER, signer], bank.vm.latest_blockhash())
        row = execute(bank, tx, steps, error)
        groups[action].append(row)
        output.write(json.dumps(dict(population=count, action=action, index=index,
                                     slot=slot, **row), separators=(",", ":")) + "\n")

    def token(owner, amount):
        data = bytes(f.TokenAccount(f.MINT, owner, amount, None, f.TokenAccountState.Initialized, None, 0))
        return f.Account(bank.token_rent, data, f.TOKEN)

    def verify(available, remaining, tickets, closed=False):
        data = bytes(pool) + pack("<QQQQ", remaining, available, f.END, int(closed))
        check(get(state) == f.Account(bank.state_rent, data, f.PID), "campaign")
        check(get(pool) == (None if closed else token(state, remaining)), "custody")
        rent = bank.state_rent + tickets * bank.ticket_rent + (0 if closed else bank.token_rent)
        check(get(maker) == f.Account(CASH - rent, b"", f.SYSTEM), "maker rent", tickets)
        check(get(f.FEE_ACCOUNT) == f.Account(f.CASH - bank.fees, b"", f.SYSTEM), "fee balance")

    def route(tag, keys, writable, signer, amount):
        return f.instruction(f.PID, keys, writable, signer, pack("<BQQQ", tag, f.ORDER, amount, f.END))

    send("fund", f.MAKER, bank.call("ata"), bank.call("fund", count))
    verify(count, count, 0)
    check(get(f.SOURCE) == token(maker, f.SUPPLY - count), "deposit")
    people = []
    system_account = f.Account(f.CASH, b"", f.SYSTEM)
    for i in range(count):
        actor = f.Keypair.from_seed(sha256((SEED + str(i)).encode()).digest())
        who = actor.pubkey()
        ticket, _ = f.Pubkey.find_program_address([b"grant", bytes(state), bytes(who)], f.PID)
        dest = f.get_associated_token_address(who, f.MINT, f.TOKEN)
        people.append((actor, ticket, dest))
        check(get(ticket) is None and get(dest) is None and get(who) is None, "repeated account", i)
        bank.vm.set_account(who, system_account)
        bank.vm.set_account(dest, token(who, 0))
        step = route(1, [maker, state, who, ticket, f.SYSTEM], [maker, state, ticket], maker, 1)
        create = pack("<IQQ", 0, bank.ticket_rent, 8) + bytes(f.PID)
        send("allocate", f.MAKER, (step, [(f.SYSTEM, [maker, ticket], create)]), index=i)
        check(get(ticket) == f.Account(bank.ticket_rent, pack("<Q", 1), f.PID), "grant", i)
        verify(count - i - 1, count, i + 1)

    for i, (actor, ticket, dest) in enumerate(people):
        who = actor.pubkey()
        step = route(2, [maker, state, who, ticket, pool, dest, f.TOKEN], [state, ticket, pool, dest], who, 1)
        send("claim", actor, (step, [(f.TOKEN, [pool, dest, state], f.transfer(1))]), index=i)
        if i == 0:
            # Transaction history is disabled to exercise the program's own duplicate check.
            send("duplicate", actor, (step, []), index=i, error=7305)
        check(get(dest) == token(who, 1), "payout", i)
        check(get(ticket) == f.Account(bank.ticket_rent, bytes(8), f.PID), "used ticket", i)
        verify(0, count - i - 1, count)

    slot = f.END
    set_slot(bank, slot)
    send("settle", f.MAKER, bank.call("settle"))
    verify(0, 0, count, closed=True)
    for i, (actor, ticket, dest) in enumerate(people):
        step = route(4, [maker, state, actor.pubkey(), ticket], [maker, ticket], maker, 0)
        send("retire", f.MAKER, (step, []), index=i)
        check(get(ticket) is None, "ticket cleanup", i)
        verify(0, 0, count - i - 1, closed=True)

    for actor, ticket, dest in people:
        check(get(actor.pubkey()) == system_account and get(dest) == token(actor.pubkey(), 1)
              and get(ticket) is None, "recipient final state", actor.pubkey())
    check(get(f.SOURCE) == token(maker, f.SUPPLY - count), "conservation")
    totals = {name: summarize(rows) for name, rows in groups.items()}
    total = sum(r["transactions"] for r in totals.values())
    check(total == 3 * count + 3, "transaction count")
    return dict(recipients=count, accepted=total - 1, rejected=1, total_paid_raw=count,
                successful_fees_lamports=bank.fees - totals["duplicate"]["fees_lamports"],
                successful_cu=sum(r["total_cu"] for k, r in totals.items() if k != "duplicate"),
                peak_ticket_rent_lamports=count * bank.ticket_rent,
                peak_maker_rent_lamports=bank.state_rent + bank.token_rent + count * bank.ticket_rent,
                retained_rent_lamports=bank.state_rent, phases=totals)


def main(app):
    image, report = load(app)
    evidence = app / "evidence"
    evidence.mkdir(exist_ok=True)
    report.update(mode="measured in sequential LiteSVM banks", seed_prefix=SEED,
                  seed_rule="sha256(utf8(prefix + decimal zero-based index))",
                  existing_destination_atas=True, measured=[], cohorts=[])
    with gzip.open(evidence / "transactions.jsonl.gz", "xt", encoding="utf-8") as output:
        for count in COUNTS:
            row = measure(image, count, output)
            report["cohorts"].append(row)
            report["measured"].append(count)
            (evidence / "scale.json").write_text(json.dumps(report, indent=2) + "\n")
            claims = row["phases"]["claim"]
            print(f'{count} recipients | {row["accepted"]} accepted | 1 duplicate rejected | '
                  f'{row["successful_cu"]} CU | {row["successful_fees_lamports"]} fee lamports | '
                  f'{row["peak_maker_rent_lamports"]} peak maker rent lamports | '
                  f'claim p50 {claims["p50_cu"]} CU p95 {claims["p95_cu"]} CU', flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
