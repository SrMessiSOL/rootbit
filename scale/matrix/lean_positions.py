"""Vary withdrawal work without changing either executable or account count."""
from dataclasses import replace
from struct import pack_into, unpack_from


def balances(data, active, short):
    # The input is the pinned exact-margin portfolio with eight settled
    # positions. Keep the 136-byte header and all eight slots on the wire.
    if (not 1 <= active <= 8 or len(data) != 904
            or unpack_from("<4Q", data, 104) != (250, 64, 64, 304)):
        raise ValueError("expected the pinned eight-position portfolio")
    out = bytearray(data)
    start = 136 + active * 96
    out[start:] = bytes(len(out) - start)
    mm, im = 8 * active, 38 * active
    # Withdrawing 10 leaves exactly enough free + locked margin, or
    # one unit less. No position's price or cached margins change.
    pack_into("<4Q", out, 104, 10 + im - mm - int(short), mm, mm, im)
    return bytes(out)


def measure(observed, replay, control, prior, candidate, reference):
    from solders.account import Account
    args, = (args for args, _, _, _ in observed if args[0] == "eight positions reversed")
    _, (withdraw,), failure, initial, pid, wallets, payer, pfl, _ = args
    position = initial[pfl]
    keys, reverse = withdraw.keys[:-8], withdraw.keys[-8:]
    forward = tuple(reversed(reverse))
    if (failure is not None or len(keys) != 7 or keys[1] != pfl
            or withdraw.data != b"\x07" + (10).to_bytes(8, "little")
            or len(set(forward)) != 8 or any(
                bytes(key) != position.data[152 + i*96:184 + i*96] for i, key in enumerate(forward))):
        raise ValueError("changed withdrawal fixture")
    rows = []
    for active in range(1, 9):
        for short in (False, True):
            data = balances(position.data, active, short)
            state = dict(initial)
            state[pfl] = Account(position.lamports, data, position.owner,
                                 position.executable, position.rent_epoch)
            for order, tail in (("forward", forward), ("reverse", reverse)):
                call = replace(withdraw, keys=keys + tail)
                label = f"withdraw {active} {order} {'short' if short else 'exact'}"
                inputs = (label, [call], 0 if short else None, state, pid, wallets, payer, pfl)
                (base, lean), before = replay(*inputs, [control, reference])
                (old, reference_cost), middle = replay(*inputs, [prior, reference])
                (test, repeated), after = replay(*inputs, [candidate, reference])
                if not (before == middle == after and lean == reference_cost == repeated and test <= old <= base):
                    raise ValueError((label, "changed input or CU regression"))
                rows.append(dict(active=active, order=order, success=not short,
                                 base_cu=base, prior_cu=old, test_cu=test, lean_cu=lean, **before))
    if len({(r["initial_sha256"], r["tx_sha256"]) for r in rows}) != 32:
        raise ValueError("expected 32 distinct withdrawal fixtures")
    return rows


def markdown(rows):
    lines = ["### Withdrawal cost at fixed capacity", "",
             "Eight portfolio slots and eight market accounts in every transaction. "
             "Vary active positions, account order and the margin threshold. "
             "Both orders list the same keys. Each cell is optimized Rootbit CU / Lean CU. "
             "Two eight-position inputs also appear in the regular replay. "
             "These diagnostics do not change coverage or the matrix denominator.", "",
             "| Active | Exact, forward | Exact, reverse | Short, forward | Short, reverse |",
             "| ---: | ---: | ---: | ---: | ---: |"]
    for active in range(1, 9):
        cells = [f'{r["test_cu"]} / {r["lean_cu"]}' for r in rows if r["active"] == active]
        lines.append(f'| {active} | ' + " | ".join(cells) + " |")
    savings = {divmod(r["prior_cu"] - r["test_cu"], r["active"]) for r in rows}
    if len(savings) == 1 and next(iter(savings))[1] == 0:
        lines.extend(["", f"Word proofs save {next(iter(savings))[0]} CU per active position "
                      "in each measured configuration."])
    return lines
