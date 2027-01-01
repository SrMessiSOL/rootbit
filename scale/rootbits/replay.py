"""Paid Core purchases in isolated, signature-verifying LiteSVM banks."""
import json
import sys
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from

from solders.account import Account
from solders.address_lookup_table_account import AddressLookupTableAccount
from solders.compute_budget import set_compute_unit_limit
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.message import MessageV0
from solders.pubkey import Pubkey
from solders.rent import Rent
from solders.transaction import VersionedTransaction
from solders.transaction_metadata import FailedTransactionMetadata

from . import candy
from .candy import ATA, CORE, INSTRUCTIONS, TOKEN

BASE = Path(__file__).parent
PROGRAMS = BASE / "programs"
pk = Pubkey.from_string
LOADER = pk("BPFLoaderUpgradeab1e11111111111111111111111")
ALT = pk("AddressLookupTab1e1111111111111111111111111")
SYSTEM = Pubkey.default()
PID = pk("DkrgwnoijggWG6377VpJQeifdZ1YnT8RtXpXJ3VJRe5V")
CURRENCY = pk("EPtvcFkQw2pU3U8xG9yvQ88NJQwEwAj2zN5YB8e2KRby")
DEST = pk("7m8quR7iUq8NELjLDaRMrnzZ8cQ8nL9XYKndYmL9f5yY")
TREASURY = pk("Dx92jhW3bxBTCCdQndK6ZS4xpRV9FgmhggaWRKhfuSR6")
COLLECTION = pk("E5mhbDU9CnGNua7DNqWbiSnzek47nqymjiNYk3GEiEnU")
AUTHORITY = pk("EMddrZE7HfZHgaByP9GEFh7QozSiNeh8549fceMt5Yf9")
TEAM = pk("5zk5popDoxcRAnDb7jftY2PCp5iuU1FqZAJWajYsDK47")
CONTROL = pk("7nvWawthZuZ8vUgaLTpgAeCAMXCijy8zhgFMkviFgKzW")
PUBLIC = [CURRENCY, DEST, TREASURY, TOKEN, INSTRUCTIONS, COLLECTION, AUTHORITY,
          TEAM, CORE, SYSTEM, CONTROL]
PRICE = 100_000_000_000
PACKET = 1232
SIZES = (1, 2, 4, 8)
FAILURES = {"short": 6118, "limit": 6180, "paused": 6157, "supply": 6112}
PREFIX = "https://rootbit.org/collection/unrevealed.json#"
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"
SOURCES = [
    (0, "mint", "a89a23297eed68e600c15b68835a57e9560db6448782303484f94de4445dd293"),
    (2, "payment", "191aff97ad98b0198701b1941173158d1838a9c61bae2f3bd849068b9355f4f5"),
    (5, "counter", "e19f49e58f098d9f35317a12611f9ce89f4f76209a157365ba8161e17fd1d9bd"),
]


def digest(data):
    return sha256(data).hexdigest()


def program(kind, out):
    if kind in ("candy", "hidden"):
        return None
    if kind == "full":
        image = (PROGRAMS / "rootbits.so").read_bytes()
        assert digest(image) == "63e0568babc5829231aa70c9804a297a25cf3f7a4061ccdc0d04dc92779bd36d"
        return image
    if kind == "rootbit":
        from rb.build_profile import DISPATCH, NAME
        from rb.dispatch import bundle
        routes = []
        for tag, name, expected in SOURCES:
            source = (BASE / "source" / (name + ".root")).read_text()
            assert digest(source.encode()) == expected, (name, digest(source.encode()))
            routes.append((tag, source))
        image = bundle(routes, **DISPATCH)
        (out / "rootbit.so").write_bytes(image)
        print(NAME, dict(DISPATCH), flush=True)
        return image
    assert kind in ("native", "anchor")
    return (out / (kind + ".so")).read_bytes()


def wallet(label):
    return Keypair.from_seed(sha256(("rootbits:offline:" + label).encode()).digest())


def ata(owner):
    return Pubkey.find_program_address([bytes(owner), bytes(TOKEN), bytes(CURRENCY)], ATA)[0]


def token_data(owner, amount):
    # Token-2022 account with ImmutableOwner.
    return (bytes(CURRENCY) + bytes(owner) + pack("<Q", amount) + bytes(36)
            + b"\x01" + bytes(56) + b"\x02\x07\x00\x00\x00")


def custom(buyer, source, counter, fresh, assets):
    def ix(payload, keys, writable, signers):
        return Instruction(PID, bytes(payload), [
            AccountMeta(key, i in signers, i in writable) for i, key in enumerate(keys)
        ])
    result = []
    if fresh:
        result.append(ix([5], [buyer, counter, SYSTEM], {0, 1}, {0}))
    result.append(ix([2, len(assets)], [buyer, source, CURRENCY, DEST, TREASURY, TOKEN,
                                      INSTRUCTIONS, counter], {0, 1, 3, 7}, {0}))
    for index, asset in enumerate(assets, 1):
        result.append(ix([0, index], [buyer, asset, COLLECTION, AUTHORITY, TEAM, CORE,
                                     SYSTEM, CORE, CORE, CORE, INSTRUCTIONS, TREASURY,
                                     CONTROL], {0, 1, 2}, {0, 1}))
    return result


def sign(vm, payer, assets, ixs, addresses):
    tables = []
    if addresses:
        key = wallet("lookup").pubkey()
        raw = pack("<IQQBB", 1, 2**64 - 1, 0, 0, 0) + bytes(34) + b"".join(map(bytes, addresses))
        vm.set_account(key, Account(vm.minimum_balance_for_rent_exemption(len(raw)), raw, ALT))
        tables.append(AddressLookupTableAccount(key, addresses))
    message = MessageV0.try_compile(payer.pubkey(), ixs, tables, vm.latest_blockhash())
    tx = VersionedTransaction(message, [payer, *assets])
    tx.verify_and_hash_message()
    keys = list(message.account_keys)
    for lookup in message.address_table_lookups:
        keys += [addresses[i] for i in [*lookup.writable_indexes, *lookup.readonly_indexes]]
    return tx, keys


def snapshot(vm, keys):
    values = {}
    for key in sorted(set(keys), key=str):
        a = vm.get_account(key)
        values[str(key)] = None if a is None else (str(a.owner), a.lamports, digest(a.data),
                                                   a.executable, a.rent_epoch)
    return values


def asset_check(vm, asset, owner, index, machine):
    account = vm.get_account(asset)
    suffix = "0" + str(index) if machine else ALPHABET[index // 32] + ALPHABET[index % 32]
    uri = (PREFIX + suffix).encode()
    data = (b"\x01" + bytes(owner) + b"\x02" + bytes(COLLECTION) + pack("<I", 10)
            + b"Unrevealed" + pack("<I", len(uri)) + uri + b"\x00")
    assert account.owner == CORE and account.data == data, (index, account.data, data)
    return account.lamports


def trace(meta, keys):
    rows = []
    for outer, group in enumerate(meta.inner_instructions()):
        for item in group:
            ix = item.instruction()
            rows.append([outer, item.stack_height(), str(keys[ix.program_id_index]),
                         [str(keys[i]) for i in ix.accounts], bytes(ix.data).hex()])
    return rows


def run(kind, image, sample, n, case, split=False):
    vm = LiteSVM().with_transaction_history(0)
    vm.set_rent(Rent(2575))
    vm.warp_to_slot(100)
    assert vm.get_sigverify() and vm.minimum_balance_for_rent_exemption(170) == 767350
    machine = kind in ("candy", "hidden")
    programs = [(TOKEN, "token"), (CORE, "core")]
    if machine:
        programs += [(candy.MACHINE, "machine"), (candy.GUARD, "guard")]
    else:
        vm.add_program_with_loader(PID, image, LOADER)
    for address, file in programs:
        vm.add_program_with_loader(address, (PROGRAMS / (file + ".so")).read_bytes(), LOADER)
    payer = wallet(f"buyer-{sample}")
    buyer = payer.pubkey()
    source = ata(buyer)
    assert ata(TREASURY) == DEST
    sold = {"supply": 1025 - n, "edge": 1024 - n, "limit": 9 - n}.get(case, 0)
    prior = {"limit": 9 - n, "edge": 8 - n}.get(case, 0)
    amount = PRICE * n - (case == "short")
    paused = case == "paused"
    vm.set_account(buyer, Account(10**10, b"", SYSTEM))
    vm.set_account(CURRENCY, Account(1326125, (PROGRAMS / "mint.bin").read_bytes(), TOKEN))
    for owner, balance in [(buyer, amount), (TREASURY, 0)]:
        vm.set_account(ata(owner), Account(767350, token_data(owner, balance), TOKEN))
    data = bytearray((PROGRAMS / "collection.bin").read_bytes())
    data[95:103] = pack("<II", sold, sold)
    vm.set_account(COLLECTION, Account(1030000, bytes(data), CORE))
    if machine:
        cm = candy.prepare(vm, buyer, COLLECTION, CURRENCY, DEST, sold, prior, paused,
                           exact=kind == "candy")
        counter = cm.counter
    else:
        counter = Pubkey.find_program_address([b"rootbit-limit-v1", bytes(buyer)], PID)[0]
        if prior:
            vm.set_account(counter, Account(vm.minimum_balance_for_rent_exemption(1), bytes([prior]), PID))
        vm.set_account(CONTROL, Account(vm.minimum_balance_for_rent_exemption(34),
                                      bytes([2 if paused else 1]) + bytes(33), PID))
    result = dict(sample=sample, n=n, case=case, split=split, parts=[])
    done = 0
    for chunk in ([4, 4] if split else [n]):
        assets = [wallet(f"asset-{sample}-{i}") for i in range(done, done + chunk)]
        ids = [a.pubkey() for a in assets]
        body = ([cm.mint(k) for k in ids] if machine else
                custom(buyer, source, counter, not (prior + done), ids))
        common = PUBLIC
        if machine:
            common = list(dict.fromkeys(m.pubkey for ix in body for m in ix.accounts
                                        if m.pubkey not in [buyer, source, counter, *ids]))
        budget = [set_compute_unit_limit(800_000)] if chunk < 8 else []
        table = common if chunk >= 5 else []
        tx, keys = sign(vm, payer, assets, budget + body, table)
        part = dict(n=chunk, bytes=len(bytes(tx)), signatures=len(tx.signatures),
                    packet_sha256=digest(bytes(tx)), alt=len(table))
        result["parts"].append(part)
        if part["bytes"] > PACKET:
            # Remove budget and load every eligible non-signer, even buyer-specific PDAs.
            best, _ = sign(vm, payer, assets, body, [*common, source, counter])
            part["min_bytes"] = len(bytes(best))
            if part["min_bytes"] > PACKET:
                assert machine and chunk == 8 and not split
                part["status"] = "oversize"
                break
            tx, keys = sign(vm, payer, assets, budget + body, common)
            part.update(bytes=len(bytes(tx)), packet_sha256=digest(bytes(tx)), alt=len(common))
            assert part["bytes"] <= PACKET, part
        assert len(tx.signatures) == chunk + 1
        touched = [k for k in keys if k != buyer]
        before = snapshot(vm, touched)
        lamports = vm.get_balance(buyer)
        initial_counter = vm.get_balance(counter) or 0
        collection = bytearray(vm.get_account(COLLECTION).data)
        response = vm.send_transaction(tx)
        failed = isinstance(response, FailedTransactionMetadata)
        meta = response.meta() if failed else response
        # Shortfall, wallet cap and sellout only affect item eight. With two
        # packets the first four must stay committed. A pause blocks both.
        expect_failure = case in FAILURES and (not split or done > 0 or case == "paused")
        assert failed == expect_failure, (kind, n, case, done, response if failed else "unexpected success")
        calls = trace(meta, keys)
        transfers = [row for row in calls if row[2] == str(TOKEN)]
        creates = [row for row in calls if row[2] == str(CORE)]
        after = snapshot(vm, touched)
        debit = lamports - vm.get_balance(buyer)
        part.update(cu=meta.compute_units_consumed(), fee=meta.fee(), debit=debit,
                    status="rejected" if failed else "ok", calls=calls, payments=len(transfers),
                    core=len(creates), state=digest(json.dumps(after, sort_keys=True).encode()))
        assert meta.fee() == 5000 * len(tx.signatures)
        if failed:
            part["error"] = str(response.err())
            assert before == after and debit == meta.fee(), (case, debit, meta.fee())
            if not machine:
                assert str(FAILURES[case]) in part["error"], part["error"]
            if case == "supply":
                assert len(creates) == chunk - 1, (case, part)
            break
        expected = chunk if machine else 1
        assert len(transfers) == expected and len(creates) == chunk
        for row in transfers:
            assert row[3] == list(map(str, (source, CURRENCY, DEST, buyer)))
            assert row[4] == pack("<BQB", 12, PRICE * chunk // expected, 6).hex()
        rent = sum(asset_check(vm, k, buyer, sold + done + i, kind == "hidden")
                   for i, k in enumerate(ids))
        done += chunk
        assert vm.get_account(source).data == token_data(buyer, amount - PRICE * done)
        assert vm.get_account(DEST).data == token_data(TREASURY, PRICE * done)
        collection[95:103] = pack("<II", sold + done, sold + done)
        assert vm.get_account(COLLECTION).data == bytes(collection)
        if machine:
            assert cm.redeemed(vm) == sold + done and cm.purchases(vm) == prior + done
        else:
            a = vm.get_account(counter)
            assert a.owner == PID and a.data == bytes([prior + done])
        counter_rent = vm.get_balance(counter) - initial_counter
        part.update(counter_lamports=counter_rent, asset_lamports=rent, paid=chunk * PRICE)
        assert debit == meta.fee() + rent + counter_rent, (debit, rent, counter_rent, part)
    result["completed"] = done
    return result


def main(kind, folder):
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    image = program(kind, out)
    rows = []
    for n in SIZES:
        for case in ["buy", "edge", *FAILURES]:
            for sample in range(5 if case == "buy" else 1):
                row = run(kind, image, sample, n, case)
                rows.append(row)
                if row["parts"][0]["status"] == "oversize":
                    rows.append(run(kind, image, sample, n, case, split=True))
            print(kind, n, case, [(p["status"], p["bytes"], p.get("cu")) for p in rows[-1]["parts"]],
                  flush=True)
    report = dict(kind=kind, elf_bytes=len(image) if image else None,
                  elf_sha256=digest(image) if image else None, rows=rows)
    (out / (kind + ".json")).write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
