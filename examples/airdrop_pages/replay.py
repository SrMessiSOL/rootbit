"""Replay paged distributions, then compare with the measured individual-ticket control."""
from collections import defaultdict
import gzip
from hashlib import sha256
from importlib.metadata import version
from itertools import batched
import json
from pathlib import Path
from struct import pack, unpack
import sys

# The installed CLI compiles a clean copy. This independent oracle runs from the checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "airdrop"))
from validation import check, f, set_slot
from scale import CASH, COUNTS, SEED, summarize

WIDTH, CREATE_BATCH, CLOSE_BATCH = 4, 3, 12
STATE_SIZE, PAGE_SIZE = 96, 160
MAKER = f.CREATOR
SYSTEM_ACCOUNT = f.Account(f.CASH, b"", f.SYSTEM)


def words(key):
    return unpack("<4Q", bytes(key))


def destination(key):
    return f.get_associated_token_address(key, f.MINT, f.TOKEN)


def create(key, size, rent):
    return f.SYSTEM, [MAKER, key], pack("<IQQ", 0, rent, size) + bytes(f.PID)


class Distribution:
    def __init__(self, image, count):
        self.bank = f.Drop(image, f.ORDER)
        self.vm = self.bank.vm
        self.get = self.vm.get_account
        self.state, self.pool = self.bank.state, self.bank.pool
        self.state_rent, self.page_rent = (self.vm.minimum_balance_for_rent_exemption(size)
                                           for size in (STATE_SIZE, PAGE_SIZE))
        self.vm.set_account(MAKER, f.Account(CASH, b"", f.SYSTEM))
        self.slot = f.START
        set_slot(self.bank, self.slot)
        self.rows = []
        self.people = []
        self.pages = {}
        for i in range(count):
            signer = f.Keypair.from_seed(sha256((SEED + str(i)).encode()).digest())
            who = signer.pubkey()
            dest = destination(who)
            check(self.get(who) is None and self.get(dest) is None, "duplicate recipient", i)
            self.vm.set_account(who, SYSTEM_ACCOUNT)
            self.vm.set_account(dest, self.token(who, 0))
            self.people.append(signer)

    def token(self, owner, amount):
        data = bytes(f.TokenAccount(f.MINT, owner, amount, None, f.TokenAccountState.Initialized, None, 0))
        return f.Account(self.bank.token_rent, data, f.TOKEN)

    def page(self, number):
        if number not in self.pages:
            seeds = [b"page", bytes(self.state), pack("<Q", number)]
            self.pages[number] = f.Pubkey.find_program_address(seeds, f.PID)[0]
        return self.pages[number]

    def verify_page(self, number, keys, amounts):
        data = b"".join(map(bytes, keys)) + pack("<4Q", *amounts)
        check(self.get(self.page(number)) == f.Account(self.page_rent, data, f.PID), "grant page", number)

    def verify(self, available, remaining, pages, last, source_debit, *, gift=0, closed=False):
        data = bytes(self.pool) + pack("<QQQQ", remaining, available, f.END, int(closed)) + bytes(last)
        check(self.get(self.state) == f.Account(self.state_rent, data, f.PID), "campaign")
        check(self.get(self.pool) == (None if closed else self.token(self.state, remaining + gift)), "pool")
        check(self.get(f.SOURCE) == self.token(MAKER, f.SUPPLY - source_debit), "maker token account")
        rent = self.state_rent + pages * self.page_rent + (0 if closed else self.bank.token_rent)
        check(self.get(MAKER) == f.Account(CASH - rent, b"", f.SYSTEM), "maker rent")

    def fund(self, amount):
        instruction, calls = self.bank.call("fund", amount)
        return self.bank.call("ata"), (instruction, [create(self.state, STATE_SIZE, self.state_rent), calls[1]])

    def allocate(self, number, users, amounts, *, used=WIDTH, signed=True):
        page = self.page(number)
        data = pack("<BQQQB4Q", 1, f.ORDER, f.END, number, used, *amounts)
        keys = [MAKER, self.state, page, *users, f.SYSTEM]
        step = f.instruction(f.PID, keys, [MAKER, self.state, page], MAKER if signed else None, data)
        return step, [create(page, PAGE_SIZE, self.page_rent)]

    def claim(self, number, index, who, amount, *, wallet=None, signed=True, until=f.END, actual=None):
        page = self.page(number if actual is None else actual)
        dest = wallet or destination(who)
        data = pack("<BQQQQB", 2, f.ORDER, amount, until, number, index)
        keys = [MAKER, self.state, who, page, self.pool, dest, f.TOKEN]
        writable = [self.state, page, self.pool, dest]
        step = f.instruction(f.PID, keys, writable, who if signed else None, data)
        return step, [(f.TOKEN, [self.pool, dest, self.state], f.transfer(amount))]

    def retire(self, number, *, until=f.END):
        page = self.page(number)
        keys = [MAKER, self.state, page]
        data = pack("<BQQQQ", 4, f.ORDER, 0, until, number)
        return f.instruction(f.PID, keys, [MAKER, page], MAKER, data), []

    def send(self, label, *steps, actor=f.MAKER, cosigner=None, error=None, slot=None, index=None):
        if slot is not None:
            self.slot = slot
            set_slot(self.bank, slot)
        signers = [f.PAYER] if actor is None else [f.PAYER, actor]
        if cosigner is not None:
            signers.append(cosigner)
        tx = f.Transaction.new_signed_with_payer([s for s, _ in steps], f.FEE_ACCOUNT,
                                                 signers, self.vm.latest_blockhash())
        raw = bytes(tx)
        check(len(raw) <= 1232, label, "oversize transaction", len(raw))
        tx.verify()
        addresses = tx.message.account_keys
        before = {k: self.get(k) for k in addresses if k != f.FEE_ACCOUNT} if error else {}
        result = self.vm.send_transaction(tx)
        failed = isinstance(result, f.FailedTransactionMetadata)
        meta = result.meta() if failed else result
        failure_index = len(steps) - 1 if error else None
        expected = None if error is None else f.TransactionErrorInstructionError(
            failure_index, f.InstructionErrorCustom(error))
        observed = result.err() if failed else None
        check(observed == expected, label, observed, expected, meta.logs())
        for key, account in before.items():
            check(self.get(key) == account, label, "rollback", key)
        check(meta.fee() == len(signers) * 5000 and meta.compute_units_consumed() > 0, label, "cost")
        self.bank.fees += meta.fee()
        check(self.get(f.FEE_ACCOUNT) == f.Account(f.CASH - self.bank.fees, b"", f.SYSTEM), "fee balance")
        actual = []
        for i, group in enumerate(meta.inner_instructions()):
            for call in group:
                ix = call.instruction()
                actual.append((i, call.stack_height(), addresses[ix.program_id_index],
                               [addresses[k] for k in ix.accounts], bytes(ix.data)))
        wanted = [(i, 2, *entry) for i, (_, calls) in enumerate(steps)
                  if i != failure_index or error == 1 for entry in calls]
        check(actual == wanted, label, "CPI trace", actual, wanted)
        self.rows.append(dict(action=label, index=index, slot=self.slot, tx_sha256=sha256(raw).hexdigest(),
                              size=len(raw), instructions=len(steps), error=error, failed_instruction=failure_index,
                              fee=meta.fee(), cu=meta.compute_units_consumed(), cpis=len(actual)))


def controls(image):
    d = Distribution(image, 8)
    people = sorted(d.people, key=lambda signer: words(signer.pubkey()))
    keys = [p.pubkey() for p in people]
    first, second = keys[:4], keys[3:7]
    page0 = d.allocate(0, first, (7, 6, 5, 0), used=3)
    page1 = d.allocate(1, second, (4, 8, 0, 0), used=2)
    alice = d.claim(0, 0, keys[0], 7)
    call = d.bank.call

    d.send("no deposit", *d.fund(0), error=7302)
    d.send("failed SPL funding", *d.fund(f.SUPPLY + 1), error=1)
    d.send("deposit", *d.fund(32))
    d.verify(32, 32, 0, bytes(32), 32)
    d.send("missing maker", d.allocate(0, first, (1, 1, 1, 1), signed=False), actor=None, error=3)
    d.send("empty page", d.allocate(0, first, (0, 0, 0, 0), used=0), error=7311)
    d.send("fifth entry", d.allocate(0, first, (1, 1, 1, 1), used=5), error=7311)
    d.send("zero grant", d.allocate(0, first, (1, 1, 0, 1)), error=7302)
    d.send("funded padding", d.allocate(0, first, (1, 1, 0, 1), used=2), error=7302)
    d.send("unordered page", d.allocate(0, first[::-1], (1, 1, 1, 1)), error=7310)
    last = d.allocate(2, keys[5:] + keys[:1], (1, 2, 0, 0), used=2)
    d.send("third allocation over budget reverts two pages", page0, page1, last, error=7304)
    d.verify(32, 32, 0, bytes(32), 32)
    d.send("three grants", page0)
    d.verify_page(0, first, (7, 6, 5, 0))
    d.verify(14, 32, 1, keys[2], 32)
    d.send("duplicate page", page0, error=6)
    d.send("padding cannot claim", d.claim(0, 3, keys[3], 1), actor=people[3], error=7305)
    d.send("unsigned claim", d.claim(0, 0, keys[0], 7, signed=False), actor=None, error=3)
    d.send("wrong recipient", d.claim(0, 0, keys[1], 7), actor=people[1], error=7309)
    d.send("wrong page", d.claim(1, 0, keys[0], 7, actual=0), actor=people[0], error=10)
    d.send("invalid index", d.claim(0, 4, keys[0], 7), actor=people[0], error=7311)
    d.send("false expiry", d.claim(0, 0, keys[0], 7, until=f.END + 1), actor=people[0], error=7301)
    d.send("underclaim", d.claim(0, 0, keys[0], 6), actor=people[0], error=7306)
    d.send("redirect", d.claim(0, 0, keys[0], 7, wallet=destination(keys[1])), actor=people[0], error=7308)
    d.send("second payout reverts first", alice, alice, actor=people[0], error=7305)
    third = d.claim(0, 2, keys[2], 5)
    d.send("third recipient goes first", third, actor=people[2])
    d.send("repeat third claim", third, actor=people[2], error=7305)
    d.send("spent recipient in another page", d.allocate(1, keys[2:6], (1, 1, 1, 1)), error=7310)
    d.verify_page(0, first, (7, 6, 0, 0))
    d.verify(14, 27, 1, keys[2], 32)
    d.send("previous spare becomes active", page1)
    d.send("claim from second page", d.claim(1, 0, keys[3], 4), actor=people[3])
    d.send("final eligible slot", d.claim(0, 1, keys[1], 6), actor=people[1], slot=f.END - 1)
    d.verify_page(0, first, (7, 0, 0, 0))
    d.verify_page(1, second, (0, 8, 0, 0))
    d.verify(2, 17, 2, keys[4], 32)
    d.send("early close", d.retire(0), error=7307)
    d.send("early settlement", call("settle"), error=7303)
    d.send("claim at deadline", alice, actor=people[0], error=7303, slot=f.END)
    d.send("allocate at deadline", last, error=7303)
    d.send("unsigned settlement", call("settle", signature=False), actor=None, error=3)
    d.send("redirected settlement", call("settle", wallet=destination(keys[0])), error=7308)
    d.send("unsolicited transfer", call("gift", 3))
    d.verify(2, 17, 2, keys[4], 35, gift=3)
    d.send("return 15 unpaid plus 2 unassigned plus 3 extra", call("settle", sweep=20))
    d.verify(0, 0, 2, keys[4], 15, closed=True)
    # The closed custody ATA fails the account layout check before the handler.
    # Recreate it in the same transaction to isolate the campaign's closed flag.
    d.send("absent custody after settlement", alice, actor=people[0], error=6)
    d.send("recreated custody cannot revive a grant", call("ata"), alice,
           cosigner=people[0], error=7307)
    d.verify(0, 0, 2, keys[4], 15, closed=True)
    d.send("closed allocation", last, error=7307)
    d.send("stale second retirement reverts first", d.retire(0), d.retire(1, until=f.END + 1), error=7301)
    d.send("retire both", d.retire(0), d.retire(1))
    d.verify(0, 0, 0, keys[4], 15, closed=True)
    check(all(d.get(d.page(i)) is None for i in (0, 1, 2)), "page cleanup")
    for key, paid in zip(keys, (0, 6, 5, 4, 0, 0, 0, 0), strict=True):
        check(d.get(destination(key)) == d.token(key, paid), "payout", key)
    d.send("cannot reopen", *d.fund(32), error=6)

    # Synthetic keys isolate comparison of words 1, 2 and 3. They never sign.
    t = Distribution(image, 0)
    tied = [f.Pubkey.from_bytes(pack("<4Q", *parts)) for parts in
            ((1, 1, 1, 1), (1, 1, 1, 2), (1, 1, 2, 0), (1, 2, 0, 0))]
    for key in tied:
        t.vm.set_account(key, SYSTEM_ACCOUNT)
    t.send("prefix fixture", *t.fund(4))
    t.send("descending last word", t.allocate(7, [tied[1], tied[0], *tied[2:]], (1, 1, 1, 1)), error=7310)
    t.send("equal prefixes", t.allocate(7, tied, (1, 1, 1, 1)))
    t.verify_page(7, tied, (1, 1, 1, 1))
    t.verify(0, 4, 1, tied[-1], 4)
    return d.rows + t.rows


def measure(image, count, output):
    d = Distribution(image, count)
    keys = sorted((actor.pubkey() for actor in d.people), key=words)
    grouped = list(batched(keys, WIDTH))
    pages = len(grouped)
    grants = [[1] * WIDTH for _ in grouped]
    location = {key: divmod(i, WIDTH) for i, key in enumerate(keys)}
    check(count == pages * WIDTH == len(location), "expected full pages")
    d.send("fund", *d.fund(count))
    d.verify(count, count, 0, bytes(32), count)
    for batch in batched(range(pages), CREATE_BATCH):
        d.send("allocate", *(d.allocate(i, grouped[i], grants[i]) for i in batch), index=batch[0])
        for i in batch:
            d.verify_page(i, grouped[i], grants[i])
        created = batch[-1] + 1
        d.verify(count - created * WIDTH, count, created, grouped[created - 1][-1], count)

    # Only provisioning is sorted. The payout order matches the control.
    for i, actor in enumerate(d.people):
        who = actor.pubkey()
        page, position = location[who]
        step = d.claim(page, position, who, 1)
        d.send("claim", step, index=i, actor=actor)
        if i == 0:
            d.send("duplicate", step, index=i, actor=actor, error=7305)
        grants[page][position] = 0
        d.verify_page(page, grouped[page], grants[page])
        check(d.get(destination(who)) == d.token(who, 1), "individual payout", i)
        d.verify(0, count - i - 1, pages, keys[-1], count)

    d.send("settle", d.bank.call("settle"), slot=f.END)
    d.verify(0, 0, pages, keys[-1], count, closed=True)
    for batch in batched(range(pages), CLOSE_BATCH):
        d.send("retire", *(d.retire(i) for i in batch), index=batch[0])
        for i in batch:
            check(d.get(d.page(i)) is None, "retired page", i)
        d.verify(0, 0, pages - batch[-1] - 1, keys[-1], count, closed=True)

    for key in keys:
        check(d.get(key) == SYSTEM_ACCOUNT and d.get(destination(key)) == d.token(key, 1),
              "recipient conservation", key)
    groups = defaultdict(list)
    for row in d.rows:
        groups[row["action"]].append(row)
        output.write(json.dumps(dict(population=count, **row), separators=(",", ":")) + "\n")
    phases = {name: summarize(rows) for name, rows in groups.items()}
    successes = [r for r in d.rows if r["error"] is None]
    check(len(successes) == count + 2 + (pages + CREATE_BATCH - 1) // CREATE_BATCH +
          (pages + CLOSE_BATCH - 1) // CLOSE_BATCH and len(d.rows) == len(successes) + 1, "count")
    return dict(recipients=count, accepted=len(successes), rejected=1, total_paid_raw=count, pages=pages,
                successful_fees_lamports=sum(r["fee"] for r in successes),
                successful_cu=sum(r["cu"] for r in successes),
                max_wire_bytes=max(r["size"] for r in d.rows), max_tx_cu=max(r["cu"] for r in d.rows),
                peak_page_rent_lamports=pages * d.page_rent,
                peak_maker_rent_lamports=d.state_rent + d.bank.token_rent + pages * d.page_rent,
                retained_rent_lamports=d.state_rent, phases=phases)


def compare(row, control):
    check(row["recipients"] == control["recipients"] == control["total_paid_raw"], "population")
    check(row["rejected"] == control["rejected"] == 1, "duplicate control")
    delta = {k: row[k] - control[k] for k in ("accepted", "successful_fees_lamports", "successful_cu",
                                             "peak_maker_rent_lamports", "retained_rent_lamports")}
    check(delta["accepted"] < 0 and delta["peak_maker_rent_lamports"] < 0, "no savings", delta)
    row["difference_from_control"] = delta
    claim = row["phases"]["claim"]
    print(f'{row["recipients"]} recipients | {row["pages"]} pages | {row["accepted"]} accepted | '
          f'1 duplicate rejected | {row["successful_cu"]} CU | {row["successful_fees_lamports"]} fee lamports | '
          f'{row["peak_maker_rent_lamports"]} peak maker rent | {row["retained_rent_lamports"]} retained | '
          f'claim p50 {claim["p50_cu"]} p95 {claim["p95_cu"]} CU | '
          f'max transaction {row["max_wire_bytes"]} bytes, {row["max_tx_cu"]} CU', flush=True)


def main(evidence):
    image = Path("build/program.so").read_bytes()
    manifest = json.loads(Path("build/manifest.json").read_bytes())
    digest = sha256(image).hexdigest()
    check(digest == manifest["elf_sha256"] and manifest["profile"] == "experimental", "bundle")
    check([h["tag"] for h in manifest["handlers"]] == list(range(5)), "handlers")
    history = controls(image)
    rejected = sum(r["error"] is not None for r in history)
    print(f'{len(image)} bytes | {digest} | controls {len(history) - rejected} accepted, {rejected} rejected')
    original = json.loads((evidence / "scale.json").read_bytes())
    check(original["profile"] == "experimental" and original["solders"] == version("solders")
          and original["program"] == str(f.PID) and original["seed_prefix"] == SEED
          and original["existing_destination_atas"] and original["measured"] == list(COUNTS), "control run")
    report = dict(elf_sha256=digest, elf_bytes=len(image), profile=manifest["profile"],
                  control_elf_sha256=original["elf_sha256"], control_elf_bytes=original["elf_bytes"],
                  solders=version("solders"), program=str(f.PID), seed_prefix=SEED,
                  mode="measured in sequential LiteSVM banks", existing_destination_atas=True,
                  width=WIDTH, create_batch=CREATE_BATCH, close_batch=CLOSE_BATCH,
                  controls=history, measured=[], cohorts=[])
    with gzip.open(evidence / "pages-transactions.jsonl.gz", "xt", encoding="utf-8") as output:
        for count, control in zip(COUNTS, original["cohorts"], strict=True):
            row = measure(image, count, output)
            compare(row, control)
            report["cohorts"].append(row)
            report["measured"].append(count)
            (evidence / "pages.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
