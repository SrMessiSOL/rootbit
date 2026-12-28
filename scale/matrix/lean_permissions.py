"""Unranked transfer error policy on a complete linked Core image."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256

from scale.matrix import lean


DEPOSITS = (6, 8, 24)
PAYOUTS = (7, 9, 21, 25)
TAGS = DEPOSITS + PAYOUTS


def require(ok, details):
    if not ok:
        raise ValueError(details)


def options(routes, flags):
    """Bind the reference ABI to the linker's checked terminal transfer policy."""
    require(not flags.get("runtime_cpi_writes"), "expected entry-check control")
    selected = {}
    seen = set()
    for tag, source in routes:
        if tag not in TAGS:
            continue
        roles = ("source" if tag in DEPOSITS else "destination", "vault")
        require(tag not in seen and selected.setdefault(source, roles) == roles, "ambiguous transfer policy")
        seen.add(tag)
    require(seen == set(TAGS) and len(selected) == 4
            and all(tag in TAGS or source not in selected for tag, source in routes),
            "unexpected linked transfer handlers")
    return dict(flags, runtime_cpi_writes=selected)


def probes(check, args):
    """Exercise two faults, late rollback and privileges merged by the message."""
    from solders.pubkey import Pubkey
    _, (call,), failure, initial, pid, _, _, _, _ = args
    keys = call.keys
    tag = call.data[0]
    locked, = [k for k in (keys[3], keys[5]) if k not in call.writable]
    require(failure == 0 and tag in TAGS and call.signed == (keys[2],) and keys[1] in call.writable,
            "changed read-only transfer")
    local = tuple(k for k in call.writable if k != keys[1])
    yield "unsigned", [replace(call, signed=())], initial, 0, "MissingRequiredSignature"
    yield "local readonly", [replace(call, writable=local)], initial, 0, "InvalidAccountData"
    yield "truncated", [replace(call, data=call.data[:8])], initial, 0, "InvalidInstructionData"
    # Zero withdraws the entire reward on 21. Other routes require a positive amount.
    zero = "PrivilegeEscalation" if tag == 21 else 103
    yield "zero", [replace(call, data=bytes([tag])+bytes(8))], initial, 0, zero
    if locked == keys[3]:
        yield "both readonly", [replace(call, writable=(keys[1],))], initial, 0, "PrivilegeEscalation"

    # First change the matcher of an independent portfolio. If the second
    # instruction fails, even this unrelated account must return to its prior state.
    prior = Pubkey.from_bytes(sha256(b"permission-order/portfolio").digest())
    require(prior not in initial and prior not in keys, "overlapping portfolio")
    original = b"PFLO" + bytes(4) + bytes(keys[0]) + bytes(keys[2]) + bytes(832)
    state = {**initial, prior: check.Account(check.DEPOSIT, original, pid)}
    assign = check.Call(b"\x16", (prior, keys[2], keys[0]), (keys[2],), (prior,))
    yield "late", [assign, call], state, 1, "PrivilegeEscalation"
    # The first instruction explicitly grants the previously missing right.
    # Solana computes writable privileges over the complete message.
    merged = replace(assign, keys=(prior, keys[2], locked), writable=(prior, locked))
    yield "merged", [merged, call], state, None, None


def verify_rejection(check, args, error, receipt, fixture):
    """Independently assert the actual error, all watched accounts and payer fee."""
    _, calls, failure, state, pid, wallets, payer, _, (image, _) = args
    vm = check.LiteSVM()
    vm.warp_to_slot(check.SLOT)
    vm.add_program(pid, image)
    vm.airdrop(payer, 10**9)
    for key, account in state.items():
        if account is not None:
            vm.set_account(key, account)
    ixs = [check.Instruction(pid, c.data, [check.AccountMeta(k, k in c.signed, k in c.writable)
                                         for k in c.keys]) for c in calls]
    keys = dict.fromkeys([payer, *(k for c in calls for k in c.signed)])
    tx = check.Transaction.new_signed_with_payer(ixs, payer, [wallets[k] for k in keys], vm.latest_blockhash())
    require(sha256(bytes(tx)).hexdigest() == fixture["tx_sha256"], "different signed message")
    watched = set(state) | set(tx.message.account_keys)
    before = {k: vm.get_account(k) for k in watched if k != payer}
    result = vm.send_transaction(tx)
    status = (check.InstructionErrorCustom(error) if isinstance(error, int)
              else getattr(check.InstructionErrorFieldless, error))
    require(isinstance(result, check.FailedTransactionMetadata)
            and result.err() == check.TransactionErrorInstructionError(failure, status),
            (args[0], "wrong transfer rejection"))
    meta = result.meta()
    require(meta.compute_units_consumed() == receipt and vm.get_balance(payer) == 10**9-meta.fee()
            and all(vm.get_account(k) == account for k, account in before.items())
            and not any(meta.inner_instructions()) and not meta.return_data().data,
            (args[0], "transfer rejection changed state or reached token program"))


def measure(check, routes, flags, linked, rows, observed, replay, reference, inventory, costs):
    """Use the strict checker for every history, without any gap allowance."""
    from scale.matrix.lean_profiles import delta
    require(__debug__ and sha256(reference).hexdigest() == lean.LEAN_SHA, "expected pinned reference")
    opts = options(routes, flags)
    image = check.bundle(routes, **opts)
    verified = check.check_bundle(routes, image, reads=True, **opts)
    require(sha256(image).hexdigest() == verified["elf_sha256"] and inventory(verified) == inventory(linked),
            "different permission image or memory inventory")
    images = [image, reference]
    original_cu, readonly, additional = [], [], []
    for r, (args, kwargs, (_, lean_cu), expected), base in zip(rows, observed, costs, strict=True):
        require(kwargs == ({"gap": r["group"]} if r["group"] in ("absent", "readonly") else {}),
                "unexpected control exception")
        inputs = (*args[:-1], images)
        (cost, repeated), actual = replay(*inputs)
        require(expected == actual and repeated == lean_cu, (r["label"], "different signed probe"))
        original_cu.append(cost)
        if r["group"] != "readonly":
            continue
        verify_rejection(check, inputs, "PrivilegeEscalation", cost, actual)
        readonly.append(dict(case=r["label"], tag=args[1][0].data[0], base_cu=base, rootbit_cu=cost,
                             lean_cu=lean_cu, **actual))
        for kind, calls, state, failure, status in probes(check, args):
            label = args[0] + " " + kind
            trial = (label, calls, failure, state, *args[4:-1], images)
            (cu, other), signed = replay(*trial)
            if failure is not None:
                verify_rejection(check, trial, status, cu, signed)
            additional.append(dict(case=label, kind=kind, failure=failure, error=status,
                                   rootbit_cu=cu, lean_cu=other, **signed))
    identities = {(r["tx_sha256"], r["initial_sha256"]) for r in readonly + additional}
    require(len(original_cu) == 866 and Counter(r["tag"] for r in readonly) == Counter(TAGS*2)
            and len(additional) == 91 and len(identities) == 105, "incomplete permission replay")
    return dict(sha256=verified["elf_sha256"], prior_sha256=linked["elf_sha256"], size=len(image),
                exact=len(original_cu), change=delta(costs, original_cu), original_cu=original_cu,
                readonly=readonly, additional=additional), image


def markdown(data):
    c = data["change"]
    ro = data["readonly"]
    return ["### Optional terminal transfer permissions", "",
            f'ELF {data["size"]} bytes, SHA-256 {data["sha256"]}.',
            f'All {data["exact"]} pinned histories matched without error allowances. '
            f'The {len(ro)} read-only transfers now reject with PrivilegeEscalation. '
            f'Their combined Rootbit cost changes from {sum(r["base_cu"] for r in ro)} '
            f'to {sum(r["rootbit_cu"] for r in ro)} CU.',
            f'Across all original cases, {c["lower"]} cost less and {c["higher"]} more '
            f'({c["delta"]:+d} CU, worst change {c["worst"]:+d}).',
            f'Another {len(data["additional"])} cases check competing errors, late rollback and '
            'message-wide privilege grants. This profile changes error precedence, retains local '
            'entry checks and requires VM enforcement of writable CPI metas. These samples do '
            'not establish equivalence at compute exhaustion or for other callees. The frozen '
            'ranking and separate trade exclusions stay unchanged.']
