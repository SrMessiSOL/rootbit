"""Data-only, disposable LiteSVM project tests. Never use a wallet or RPC."""
from hashlib import sha256
import json
from pathlib import Path
import struct

from . import bundle_cli, client, project
from .build_profile import NAME, prepare
from .language import check

SUITE = "tests/litesvm.json"


def unique(fields):
    check(len(dict(fields)) == len(fields), "duplicate JSON key in " + SUITE)
    return dict(fields)


def schema(item, required, optional=()):
    check(isinstance(item, dict) and set(required) <= item.keys() <= set(required) | set(optional),
          f"expected {required}, optional {optional} in {item}")


def uint(value, bits=64):
    check(type(value) is int and 0 <= value < 1 << bits, f"expected u{bits}, got {value!r}")
    return value


def build(root):
    if project.local(root, bundle_cli.PROJECT).is_file():
        check(not project.local(root, project.MANIFEST).exists(), "ambiguous project")
        routes, names, errors = bundle_cli.load_project(root)
        image, result = bundle_cli.build(routes, NAME, errors=errors)
        return image, {names[b["tag"]]: b["abi"] for b in result["bindings"]}
    project.check_lock(root)
    metadata = {}
    _, compiler = prepare(project.source(project.local(root, "src/main.root")), metadata, NAME)
    image = compiler.build()[0]
    return image, {"main": client.interface(compiler.p, metadata)}


def account_difference(before, after, spl):
    """Summarize one mismatch without dumping keys or the whole account."""
    if before is None:
        return "expected no account, got an open account"
    if after is None:
        return "expected an open account, got no account"
    def mismatch(label, x, y):
        return f"{label} expected {x}, got {y}"
    for attr in ("owner", "lamports", "executable", "rent_epoch"):
        x, y = getattr(before, attr), getattr(after, attr)
        if x != y:
            return mismatch(attr, x, y)
    x, y = before.data, after.data
    if len(x) != len(y):
        return mismatch("length", len(x), len(y))
    if spl and len(x) >= 72 and x[64:72] != y[64:72]:
        return mismatch("SPL amount", int.from_bytes(x[64:72], "little"), int.from_bytes(y[64:72], "little"))
    for offset, (a, b) in enumerate(zip(x, y)):
        if a != b:
            return mismatch(f"data byte {offset}", a, b)
    return "account metadata differs"


def run(root=None, *, through=None):
    try:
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
    except ImportError as exc:
        raise ValueError("LiteSVM tests require solders 0.29.0. Install the preview's tools/security/litesvm.lock.") from exc

    root = root or Path.cwd()
    spec = json.loads(project.read(project.local(root, SUITE)), object_pairs_hook=unique)
    schema(spec, ("keys", "pdas", "mints", "tokens", "owned", "transactions"))
    check(all(isinstance(spec[k], dict) for k in ("pdas", "mints", "tokens", "owned")),
          "expected object for each account group")
    check(isinstance(spec["keys"], list) and isinstance(spec["transactions"], list)
          and spec["transactions"], "expected keys and at least one transaction")
    transactions = spec["transactions"]
    if through is not None:
        check(1 <= through <= len(transactions), f"--through must be between 1 and {len(transactions)}")
        print(f"Partial run | transactions 1 through {through} of {len(transactions)}")
        transactions = transactions[:through]
    image, handlers = build(root)
    pid = Pubkey.from_bytes(bytes([91]) * 32)
    vm = LiteSVM().with_transaction_history(0)
    vm.set_rent(Rent(7000))
    vm.add_program(pid, image)
    payer = Keypair.from_seed(bytes([81]) * 32)
    keys, signers = {}, {}
    vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))

    def register(name, key):
        check(isinstance(name, str) and name.isidentifier() and name not in keys and
              key not in (pid, payer.pubkey(), SYSTEM, TOKEN) and key not in keys.values(),
              f"invalid or duplicate account {name}")
        keys[name] = key

    def chunk(value):
        if type(value) is int:
            return struct.pack("<Q", uint(value))
        check(isinstance(value, str), "expected u64, literal or @account")
        return bytes(keys[value[1:]]) if value.startswith("@") else value.encode()

    def raw(words):
        check(isinstance(words, list), "expected a list of packed data fields")
        return b"".join(chunk(x) for x in words)

    def owned(words):
        data = raw(words)
        return Account(vm.minimum_balance_for_rent_exemption(len(data)), data, pid)

    def token(name, balance):
        mint, owner, *_ = spec["tokens"][name]
        data = bytes(TokenAccount(keys[mint], keys[owner], uint(balance), None,
                                  TokenAccountState.Initialized, None, 0))
        return Account(vm.minimum_balance_for_rent_exemption(len(data)), data, TOKEN)

    for name in spec["keys"]:
        pair = Keypair.from_seed(sha256(("rootbit-fixture:" + name).encode()).digest())
        register(name, pair.pubkey())
        signers[name] = pair
        vm.set_account(keys[name], Account(10**9, b"", SYSTEM))
    for name, supply in spec["mints"].items():
        register(name, Pubkey.from_bytes(sha256(("mint:" + name).encode()).digest()))
        vm.set_account(keys[name], Account(10**8, bytes(Mint(None, uint(supply), 6, True)), TOKEN))
    for name, seeds in spec["pdas"].items():
        check(isinstance(seeds, list) and 1 <= len(seeds) <= 15, "expected 1 to 15 PDA seeds")
        parts = [chunk(s) for s in seeds]
        check(all(1 <= len(p) <= 32 for p in parts), "invalid PDA seed width")
        address, _ = Pubkey.find_program_address(parts, pid)
        register(name, address)
    for name, desc in spec["tokens"].items():
        check(isinstance(desc, list) and (len(desc) == 3 or desc[3:] == ["ata"]),
              "expected [mint, authority, balance] with optional ata")
        mint, owner, balance = desc[:3]
        check(mint in spec["mints"] and owner in keys, "unknown mint or authority")
        address = (get_associated_token_address(keys[owner], keys[mint], TOKEN) if len(desc) == 4
                   else Pubkey.from_bytes(sha256(("token:" + name).encode()).digest()))
        register(name, address)
        vm.set_account(address, token(name, balance))
    for name, words in spec["owned"].items():
        check(name in spec["pdas"] or name in signers, f"unknown state {name}")
        vm.set_account(keys[name], owned(words))

    def instruction(call, signing):
        schema(call, ("args",), ("handler", "accounts", "unsigned"))
        handler = call.get("handler", "main")
        check(handler in handlers, f"unknown handler {handler!r}. Available: {', '.join(handlers)}")
        abi = handlers[handler]
        args, mapping, omit = call["args"], call.get("accounts", {}), call.get("unsigned", [])
        fields = abi["inputs"]
        suffix = abi.get("borsh")
        data = bytearray(abi["fixedInstructionBytes"] if suffix else abi["instructionBytes"])
        if "linkedSelector" in abi:
            check(fields and fields[0]["type"] == "u8" and fields[0]["offset"] == 0, "missing selector")
            data[0] = abi["linkedSelector"]
            fields = fields[1:]
        required = {f["name"] for f in fields}
        if suffix:
            required.update(f["name"] for f in suffix["fields"])
        check(isinstance(args, dict), "expected named arguments")
        if args.keys() != required:
            raise ValueError(f"{handler} arguments: missing {sorted(required - args.keys())}, "
                             f"unexpected {sorted(args.keys() - required)}")
        for field in fields:
            value, kind, start = args[field["name"]], field["type"], field["offset"]
            if kind == "pubkey":
                encoded = bytes(keys[value])
            else:
                check(kind in ("u8", "u16", "u32", "u64"), f"unsupported ABI field {kind}")
                width = int(kind[1:]) // 8
                encoded = uint(value, width * 8).to_bytes(width, "little")
            data[start:start+len(encoded)] = encoded
        if suffix:
            from .borsh import encode
            data.extend(encode(suffix, args))
        schema(mapping, (), [a["name"] for a in abi["accounts"] if not a["address"]])
        check(isinstance(omit, list) and set(omit) <= {a["name"] for a in abi["accounts"] if a["signer"]},
              "unknown unsigned role")
        metas = []
        for account in abi["accounts"]:
            role = account["name"]
            name = mapping.get(role, role)
            check(account["address"] or name in keys, f"{handler} account {role} refers to unknown fixture {name!r}")
            address = Pubkey.from_string(account["address"]) if account["address"] else keys[name]
            signed = account["signer"] and role not in omit
            if signed:
                check(name in signers and signers[name].pubkey() == address, f"no fixture signer for {role}")
                signing[address] = signers[name]
            metas.append(AccountMeta(address, signed, account["writable"]))
        check(len({m.pubkey for m in metas}) == len(metas), "duplicate instruction account")
        return Instruction(pid, bytes(data), metas)

    print(f"LiteSVM | profile {NAME} | ELF {sha256(image).hexdigest()}")
    for index, case in enumerate(transactions, 1):
        try:
            schema(case, ("name", "calls", "expect"), ("slot", "error", "cpi", "rent"))
            calls = case["calls"]
            check(isinstance(calls, list) and 1 <= len(calls) <= 16, "expected 1 to 16 calls")
            check(isinstance(case["expect"], dict), "expected account changes")
            expected_error = None
            if "error" in case:
                at, code = case["error"]
                check(uint(at, 8) < len(calls) and uint(code, 32) and not case["expect"] and not case.get("rent"),
                      "a failed transaction must roll back")
                expected_error = TransactionErrorInstructionError(at, InstructionErrorCustom(code))
            slot = uint(case.get("slot", 100), 63)
            vm.set_clock(Clock(slot, 0, 0, 0, slot))
            signing = {payer.pubkey(): payer}
            instructions = []
            for position, call in enumerate(calls):
                try:
                    instructions.append(instruction(call, signing))
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    raise ValueError(f"instruction {position}: {exc}") from exc
            tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(), list(signing.values()),
                                                  vm.latest_blockhash())
            check(len(bytes(tx)) <= 1232, "transaction exceeds the packet limit")
            tx.verify()
            prior = {k: vm.get_account(v) for k, v in keys.items()}
            expected = prior.copy()
            for key, value in case["expect"].items():
                check(key in keys and key not in spec["mints"], f"unknown or immutable account {key}")
                expected[key] = (None if value is None else
                                 token(key, value) if key in spec["tokens"] else owned(value))
            if "rent" in case:
                key = case["rent"]
                check(key in signers and key not in case["expect"] and prior[key].owner == SYSTEM,
                      "expected a system rent payer")
                delta = sum((a.lamports if a else 0) for a in expected.values())
                delta -= sum((a.lamports if a else 0) for a in prior.values())
                check(0 <= prior[key].lamports - delta < (1 << 64), "invalid rent change")
                expected[key] = Account(prior[key].lamports - delta, b"", SYSTEM)
            cash = vm.get_balance(payer.pubkey())
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            actual = result.err() if failed else None
            meta = result.meta() if failed else result
            if actual != expected_error:
                failed_at = getattr(actual, "index", None)
                if failed_at is None:
                    failed_at = at if expected_error is not None else None
                where = ""
                if type(failed_at) is int and 0 <= failed_at < len(calls):
                    where = f"instruction {failed_at} ({calls[failed_at].get('handler', 'main')}): "
                raise ValueError(f"{where}expected {expected_error}, got {actual}")
            check(meta.fee() == 5000 * len(signing)
                  and vm.get_balance(payer.pubkey()) == cash - meta.fee(), "unexpected payer fee")
            trace = [str(tx.message.account_keys[i.instruction().program_id_index])
                     for group in meta.inner_instructions() for i in group]
            if "cpi" in case:
                check(isinstance(case["cpi"], list), "expected ordered CPI targets")
                targets = [str({"spl": TOKEN, "system": SYSTEM}[t]) for t in case["cpi"]]
                check(trace == targets, f"CPI target mismatch: expected {targets}, got {trace}")
            for name, address in keys.items():
                committed = vm.get_account(address)
                if committed != expected[name]:
                    detail = account_difference(expected[name], committed, name in spec["tokens"])
                    raise ValueError(f"unexpected committed account {name}: {detail}")
            print(f"PASS {case['name']} | {case.get('error', 'accepted')} | {len(trace)} CPI | "
                  f"{meta.compute_units_consumed()} CU | fee {meta.fee()}")
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            label = case.get("name") if isinstance(case, dict) else None
            raise ValueError(f"{SUITE} transaction {index} ({label!r}): {exc}\n"
                             f"Replay: rootbit test --vm litesvm --through {index}") from exc
    print(f"{len(transactions)} signed transactions passed")
