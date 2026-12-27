"""Optional offline replay of the six-route deferred-claim staking program.

Read six pinned source files and one pinned mint fixture from a local copy.
No import from the fixture directory, RPC, wallet, deployment or beta state.
The 168-byte legacy contract is only for a separate Rust comparison.
"""

import argparse
import base64
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack

from rb.dispatch import bundle


HANDLERS = ("initialize", "open_position", "settle", "release", "pause", "recover")
SOURCE = "577ab9404cddd021a1c62be3eed2013b424361b93700c5cc5d826322fef8f7ec"
LEGACY = "c128037c7bace990571a8e00a7fed260c90c6828273d08144b0a501123d05774"
MINT = "3c6a313ece169ece860d7bfe814dc6179ba1a2fe1c95400ec0260999ed2b2b8f"
CONTROL = "f11f60d5ca32e2bdceafd0b626002f16436dc26ea186c9949d342500c16d5c9c"
OPTIONS = dict(decode_first=True, typed_ranges=True, register_alloc=True, outline=True,
               long_dispatch=False, nested=True, match_by_content=True, repeats=True, compact_math=True)
DIVISOR = 60_480_000
START = 1_800_000_000


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def snapshot(path):
    data = (Path(path) / "mint.json").read_text(encoding="utf8")
    require(sha256(data.encode()).hexdigest() == MINT, "unexpected mint fixture")
    return json.loads(data)


def routes(path):
    """Match the compact wire adapter on both sides, before compilation."""
    texts = [(Path(path) / f"{name}.root").read_text(encoding="utf8") for name in HANDLERS]
    require(sha256("\0".join(texts).encode()).hexdigest() in (SOURCE, LEGACY),
            "unexpected staking source revision")
    # The deployed six-route recipe checks tags in the dispatcher. The
    # mint view groups adjacent fixed fields into little-endian words.
    mint = ("account mint issuer_flag:u64 ignored:opaque36 flags:u64 padding:opaque110 "
            "pointer_tag:u64 pointerauth:pubkey pointer:pubkey metadata_tag:u64 "
            "update:opaque28 asset:pubkey content:opaque85\n")
    init = texts[0]
    begin = init.index("account mint ")
    guards = ("require mint.issuer_flag == 0\nrequire mint.flags == 262\n"
              f"require mint.pointer_tag == {int.from_bytes(bytes.fromhex('0000000112004000'), 'little')}\n"
              f"require mint.metadata_tag == {int.from_bytes(bytes.fromhex('1300950000000000'), 'little')}\n"
              "require mint.pointer == mint.key\nrequire mint.asset == mint.key\n")
    texts[0] = (init[:begin] + mint + init[init.index("\n", begin)+1:init.index("require mint.initialized")]
                + guards + init[init.index("require vault.size"):])
    return [(i, text.replace(f"require tag == {i}\n", "")) for i, text in enumerate(texts)]


@dataclass(frozen=True)
class Call:
    time: int
    tag: int
    actor: int = 0
    action: int = 0
    qty: int = 0
    reject: bool = False


def history(phase, *, legacy=False, scale=False):
    require(phase in (0, 1) and not (legacy and scale), "unknown staking scenario")
    expiry = (phase + 1) * 604800
    budget = (500_000_000, 5_000_000_000)[phase]
    yield Call(0, 0, qty=phase)
    if scale:
        amount = (50_000_000, 250_000_000)[phase]
        for actor in range(1000, 2000):
            yield Call(86400, 1, actor)
            yield Call(86400, 2, actor, 1, amount)
        yield Call(86400, 4, qty=1)
        yield Call(expiry - 1, 5, qty=1, reject=True)
        credits = {actor: (amount, amount * (expiry - 86400)) for actor in range(1000, 2000)}
    else:
        for actor in (2, 3):
            yield Call(0, 1, actor)
        yield Call(0, 2, 2, 1, 1_000_000_000)
        yield Call(11, 2, 3, 1, 100_000_001)
        yield Call(77, 2, 2, 2, 300_000_000)
        yield Call(77, 2, 2, 3)
        yield Call(77, 4, qty=1)
        paid, carry = divmod(77_000_000_000, DIVISOR)
        budget -= paid
        for when in (77, expiry - 1):
            yield Call(when, 5, qty=budget, reject=True)
        credits = {2: (700_000_000, carry + 700_000_000 * (expiry - 77)),
                   3: (100_000_001, 100_000_001 * (expiry - 11))}
    if not legacy:
        reserve = sum(c for _, c in credits.values()) // DIVISOR
        yield Call(expiry, 5, qty=budget - reserve + 1, reject=True)
        yield Call(expiry, 5, qty=budget - reserve)
        budget = reserve
        if not scale:
            yield Call(expiry, 5, qty=1, reject=True)
            yield Call(expiry, 4, reject=True)
    late = expiry + 365 * 86400
    for actor, (balance, credit) in credits.items():
        yield Call(late, 2, actor, 2, balance)
        yield Call(late, 2, actor, 3)
        yield Call(late, 3, actor, qty=credit % DIVISOR)
        budget -= credit // DIVISOR
    if budget:
        yield Call(late, 5, qty=budget)


class Ledger:
    """Independent state oracle. Value every live position at the pool's last update."""

    def __init__(self, phase, legacy):
        self.phase, self.legacy = phase, legacy
        self.expiry = 604800 * (phase + 1)
        self.principal = self.paused = self.updated = self.recovered = 0
        self.rewards = self.budget = (500_000_000, 5_000_000_000)[phase]
        self.positions = {}
        self.balances = {}

    def liability(self):
        return sum(credit + stake * (self.updated - checkpoint)
                   for stake, checkpoint, credit in self.positions.values())

    def apply(self, call):
        a, qty = call.actor, call.qty
        if call.reject:
            if call.tag == 4:
                require(self.paused == 2, "expected a retired pool")
            elif call.time < self.expiry:
                require(self.positions and self.principal, "expected active positions")
            else:
                credit = sum(c + b * (self.expiry - t) for b, t, c in self.positions.values())
                require(qty > self.rewards - credit // DIVISOR, "withdrawal is within the reserve")
            return 0
        if call.tag == 1:
            self.positions[a] = (0, call.time, 0)
            self.balances[a] = 10**9
        elif call.tag == 2:
            self.updated = min(self.expiry, call.time)
            stake, checkpoint, credit = self.positions[a]
            credit += stake * (self.updated - checkpoint)
            if call.action == 3:
                qty, credit = divmod(credit, DIVISOR)
                self.rewards -= qty
                self.balances[a] += qty
            else:
                delta = qty if call.action == 1 else -qty
                stake += delta
                self.principal += delta
                self.balances[a] -= delta
            self.positions[a] = stake, self.updated, credit
        elif call.tag == 3:
            stake, _, credit = self.positions.pop(a)
            require(stake == 0 and credit == qty < DIVISOR, "unsettled position")
        elif call.tag == 4:
            self.paused = qty
        elif call.tag == 5:
            if not self.legacy:
                self.updated = self.expiry
            require(self.paused and qty == self.rewards - self.liability() // DIVISOR,
                    "unexpected recovery amount")
            self.rewards -= qty
            self.recovered += qty
            self.paused = 2
        return qty

    def pool_bytes(self):
        fields = pack("<5Q", START, self.principal, self.paused, self.phase, len(self.positions))
        if not self.legacy:
            fields += pack("<2Q", START + self.updated, self.liability())
        return fields


def exercise(image, mint, phase, case=0, *, legacy=False, scale=False, rejection=13):
    """Replay one history in a fresh bank. Never load a signing key from disk."""
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.sysvar import CLOCK, RENT
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import (
        InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
    )

    def fixture(i):
        return Keypair.from_seed(sha256(f"local-only/{case}/{i}".encode()).digest())

    vm = LiteSVM()
    pid = fixture(99).pubkey()
    vm.add_program(pid, image)
    state = Ledger(phase, legacy)
    mint_id, token = (Pubkey.from_string(mint[k]) for k in ("mint", "owner"))
    mint_account = Account(mint["lamports"], base64.b64decode(mint["data"], validate=True), token)
    vm.set_account(mint_id, mint_account)
    payer, account = fixture(0), fixture(1)
    admin, pool = payer.pubkey(), account.pubkey()
    vm.airdrop(admin, 10**9)
    vm.set_account(pool, Account(10**7, bytes(168 if legacy else 184), pid))
    auth = Pubkey.find_program_address([b"stake", bytes(pool)], pid)[0]
    system = Pubkey.default()
    rent = vm.minimum_balance_for_rent_exemption(24)
    token_ids = iter(range(20000, 30000))

    def token_state(owner, amount):
        data = bytes(mint_id) + bytes(owner) + pack("<Q", amount) + bytes(36) + b"\1" + bytes(56)
        return Account(10**7, data, token)

    def new_token(owner, amount):
        key = fixture(next(token_ids)).pubkey()
        vm.set_account(key, token_state(owner, amount))
        return key

    vault = new_token(auth, 0)
    rewards = new_token(auth, state.budget)
    dest = new_token(admin, 0)
    header = b"".join(map(bytes, (admin, mint_id, vault, rewards)))
    actors = {}

    def participant(index):
        wallet = fixture(index)
        key = wallet.pubkey()
        balance = 10**7 if index >= 1000 else 10**9
        vm.airdrop(key, balance)
        position = Pubkey.find_program_address([b"position", bytes(pool), bytes(key)], pid)[0]
        actors[index] = wallet, position, new_token(key, 10**9), balance

    for index in (2, 3):
        participant(index)
    error = (InstructionErrorFieldless.InvalidArgument if rejection == "InvalidArgument"
             else InstructionErrorCustom(rejection))
    receipt = []
    fees = 0
    clock = vm.get_clock()
    for c in history(phase, scale=scale, legacy=legacy):
        clock.unix_timestamp = START + c.time
        vm.set_clock(clock)
        if c.actor:
            if c.actor not in actors:
                participant(c.actor)
            wallet, position, user, funding = actors[c.actor]
            actor = wallet.pubkey()
        signers = [payer]
        if c.tag == 0:
            signers.append(account)
            keys = [admin, pool, mint_id, vault, rewards, auth, CLOCK, token]
            writable = {admin, pool}
        elif c.tag == 1:
            signers.append(wallet)
            keys = [actor, pool, position, system, RENT, CLOCK]
            writable = {actor, pool, position}
        elif c.tag == 2:
            signers.append(wallet)
            keys = [actor, pool, position, user, vault, rewards, auth, CLOCK, token]
            writable = {actor, pool, position, user, vault, rewards}
        elif c.tag == 3:
            signers.append(wallet)
            keys = [actor, pool, position]
            writable = set(keys)
        elif c.tag == 4:
            keys = [admin, pool]
            writable = set(keys)
        else:
            keys = [admin, pool, dest, rewards, auth] + ([] if legacy else [CLOCK]) + [token]
            writable = {admin, pool, dest, rewards}
        vm.expire_blockhash()
        signed = {signer.pubkey() for signer in signers}
        ix = Instruction(pid, pack("<BBQ", c.tag, c.action, c.qty),
                         [AccountMeta(k, k in signed, k in writable) for k in keys])
        tx = Transaction.new_signed_with_payer([ix], admin, signers, vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        meta = result.meta() if failed else result
        actual = result.err() if failed else None
        expected = TransactionErrorInstructionError(0, error) if c.reject else None
        require(actual == expected, f"wrong status at {c}: {actual} vs {expected}")
        require(meta.fee() == 5000 * len(signers), f"unexpected fee at {c}")
        fees += meta.fee()
        qty = state.apply(c)
        effects = []
        if c.tag == 1:
            effects.append((system, (actor, position), pack("<IQQ", 0, rent, 24) + bytes(pid)))
        elif c.tag == 2:
            transfer = {1: (user, vault, actor), 2: (vault, user, auth), 3: (rewards, user, auth)}
            effects.append((token, transfer[c.action], pack("<BQ", 3, qty)))
        elif c.tag == 5 and not c.reject:
            effects.append((token, (rewards, dest, auth), pack("<BQ", 3, qty)))
        observed = []
        tx_keys = tx.message.account_keys
        for group in meta.inner_instructions():
            for inner in group:
                require(inner.stack_height() == 2, "unexpected CPI depth")
                instruction = inner.instruction()
                observed.append((tx_keys[instruction.program_id_index],
                                 tuple(tx_keys[i] for i in instruction.accounts), bytes(instruction.data)))
        require(observed == effects, f"unexpected CPI at {c}")
        expected_accounts = {
            pool: Account(10**7, header + state.pool_bytes(), pid),
            vault: token_state(auth, state.principal),
            rewards: token_state(auth, state.rewards),
            dest: token_state(admin, state.recovered),
            mint_id: mint_account,
        }
        if c.actor:
            active = c.actor in state.positions
            expected_accounts[user] = token_state(actor, state.balances[c.actor])
            if active:
                stake, checkpoint, credit = state.positions[c.actor]
                expected_accounts[position] = Account(rent, pack("<3Q", stake, START + checkpoint, credit), pid)
            else:
                expected_accounts[position] = None
            require(vm.get_balance(actor) == funding - (rent if active else 0), f"wrong position rent at {c}")
        require(vm.get_balance(admin) == 10**9 - fees, f"incorrect payer balance at {c}")
        digest = sha256()
        for key, value in expected_accounts.items():
            record = vm.get_account(key)
            require(record == value, f"unexpected account {list(expected_accounts).index(key)} at {c}")
            digest.update(bytes(key) + (bytes(record) if record else b"absent"))
        for key in sorted({admin, *signed} - set(expected_accounts), key=bytes):
            digest.update(bytes(key) + bytes(vm.get_account(key)))
        status = ("ok" if not failed else rejection if isinstance(rejection, str) else f"Custom({rejection})")
        receipt.append(dict(tag=c.tag, action=c.action, status=status, state_sha256=digest.hexdigest(),
                            fee=meta.fee(), cu=meta.compute_units_consumed(),
                            tx_sha256=sha256(bytes(tx)).hexdigest(),
                            cpi_sha256=sha256(b"".join(bytes(p) + b"".join(map(bytes, keys)) + data
                                                       for p, keys, data in observed)).hexdigest()))
    require(not state.positions and state.principal == state.rewards == 0
            and sum(b - 10**9 for b in state.balances.values()) + state.recovered == state.budget,
            "incomplete final settlement")
    return receipt


FLAGS = ("compact_predicates", "signed_word", "reuse_literals", "compact_scan")


def build(path, profiles):
    from tools.check_bundle import _Layout, check_flow
    from tools.check_writes import decode, entrances

    handlers = routes(path)
    images, builds = {}, {}
    require(profiles and "control" not in profiles, "supply one or more candidate profiles")
    for name, flags in {"control": {}, **profiles}.items():
        require(set(flags) <= set(FLAGS) and all(type(v) is bool for v in flags.values()),
                "unknown staking comparison option")
        options = dict(OPTIONS, **flags)
        trace = _Layout()
        image = bundle(handlers, _trace=trace, **options)
        require(image == bundle(handlers, **options), "different traced build")
        digest = sha256(image).hexdigest()
        if name == "control":
            require(digest == CONTROL, "unexpected 184-byte pool control")
        code = decode(image)
        flow = check_flow(trace, code, entrances(code))
        require(len(flow["handler_entries"]) == 6, "unexpected route count")
        images[name] = image
        builds[name] = dict(options=options, sha256=digest, elf_bytes=len(image), flow=flow)
    return images, builds


def compare(receipts):
    """Keep fees, status, state, instructions and CPI independent of the CU result."""
    costs = {}
    for name, row in receipts.items():
        effects = {k: v for k, v in row.items() if k != "cu"}
        if name == "control":
            control = effects
        else:
            require(effects == control, f"receipt mismatch in {name}")
        costs[name] = row["cu"]
    return dict(**control, cu=costs)


def totals(cases):
    return {name: dict(cu=sum(row["cu"][name] for row in cases),
                       slower=sum(row["cu"][name] > row["cu"]["control"] for row in cases),
                       faster=sum(row["cu"][name] < row["cu"]["control"] for row in cases),
                       worst_increase=max(0, max(row["cu"][name] - row["cu"]["control"] for row in cases)))
            for name in cases[0]["cu"]}


def measure(source, profiles=None, *, quick=False):
    if profiles is None:
        profiles = {"compact_scan": {"compact_scan": True}}
    snap = snapshot(source)
    images, builds = build(source, profiles)
    rows = []
    scenarios = [(phase, case, False) for phase in range(2) for case in range(1 if quick else 16)]
    if not quick:
        scenarios.extend((phase, 0, True) for phase in range(2))
    for phase, case, scale in scenarios:
        # Byte-identical images share the exact VM observations.
        measured = {im: exercise(im, snap, phase, case, scale=scale) for im in dict.fromkeys(images.values())}
        for step, history_rows in enumerate(zip(*(measured[im] for im in images.values()), strict=True)):
            row = compare(dict(zip(images, history_rows, strict=True)))
            rows.append(dict(phase=phase, actors=1000 if scale else 2, seed=case, step=step, **row))
    require(len(rows) == (42 if quick else 10684), "missing staking cases")
    denied = sum(c["status"] != "ok" for c in rows)
    require(denied == (10 if quick else 164), "missing staking rejections")
    aggregate = totals(rows)
    if not quick:
        require(aggregate["control"]["cu"] == 68_376_733, "control cost drift")
    groups = {}
    for row in rows:
        label = f'{HANDLERS[row["tag"]]}/{row["action"]} {row["status"]}'
        groups.setdefault(label, []).append(row)
    return dict(quick=quick, source_sha256=SOURCE, mint_sha256=MINT, solders=version("solders"),
                builds=builds, rejected=denied, totals=aggregate, cases=rows,
                groups={k: dict(count=len(group), profiles=totals(group)) for k, group in groups.items()})


def markdown(report):
    lines = ["### Six-route staking pool in LiteSVM", "",
             f'{len(report["cases"])} signed calls including {report["rejected"]} expected rejections. '
             '184-byte deferred-claim layout. Offline control against the same program only. '
             'Identical ELF images share replay results. The flow check covers handler boundaries. '
             'The suite does not compare Rust or deploy a program.', "",
             "| Build | ELF bytes | CU | Faster | Slower | Worst increase |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name, row in report["totals"].items():
        size = report["builds"][name]["elf_bytes"]
        lines.append(f'| {name} | {size} | {row["cu"]} | {row["faster"]} | '
                     f'{row["slower"]} | {row["worst_increase"]} |')
    lines.extend(["", "| Route/action and result | Count | " + " | ".join(report["builds"]) + " |",
                  "| --- | ---: |" + " ---: |" * len(report["builds"])])
    for label, group in report["groups"].items():
        values = " | ".join(str(row["cu"]) for row in group["profiles"].values())
        lines.append(f'| {label} | {group["count"]} | {values} |')
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--profile", action="append", help="comma-separated flags per candidate")
    args = parser.parse_args()
    require(not args.out.resolve().is_relative_to(args.source.resolve()), "write outside fixture directory")
    profiles = {key: dict.fromkeys(key.split(","), True) for key in args.profile or ["compact_scan"]}
    data = measure(args.source, profiles, quick=args.quick)
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "staking-pool.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    (args.out / "staking-pool.md").write_text(markdown(data), encoding="utf8")
    print(markdown(data))
