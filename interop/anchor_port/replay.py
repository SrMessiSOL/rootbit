"""Same signed bytes on the pinned Anchor programs and the unified Rootbit compiler."""
import argparse
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey

from rb import build_profile, bundle_cli
from scale.foundation import anchor_basics, extra
from scale.foundation.paired import ACTOR, HERE as FOUNDATION, STATE, SYSTEM


HERE = Path(__file__).resolve().parent
ROUTES = {"visits": "create_page_visits", "favorites": "set_favorites"}
# Expected numbers come from Anchor's observable first failures. Keep them
# independent of the example maps passed to the CLI.
ERRORS = {
    "visits": {"accounts": 3005, "signer.payer": 3010, "pda.page": 2006},
    "favorites": {"accounts": 3005, "signer.user": 3010, "pda.prefs": 2006},
}


def target(name):
    return anchor_basics.target("preferences" if name == "favorites" else name)


def tag(handler):
    return extra.discriminator("global:" + handler)


def builds(name):
    routes = [(tag(ROUTES[name])[0], (HERE / (name + ".root")).read_text(encoding="utf8"))]
    if name == "visits":
        # The previous increment-only example shares the same program ID.
        routes.append((tag("increment_page_visits")[0],
                       (FOUNDATION / "transition_visits.root").read_text(encoding="utf8")))
    routes.sort()
    image, info = bundle_cli.build([dict(tag=k, source=s) for k, s in routes], build_profile.NAME)
    errors = json.loads((HERE / (name + ".errors.json")).read_bytes())
    if errors != ERRORS[name]:
        raise ValueError("unexpected example error mapping")
    adapted, mapped = bundle_cli.build([dict(tag=k, source=s) for k, s in routes],
                                       build_profile.NAME, errors=errors)
    if mapped["build_manifest"]["errors"] != ERRORS[name]:
        raise ValueError("manifest omitted validation policy")
    return image, info["build_manifest"], adapted


def favorites(number, color, hobby):
    def string(data):
        return pack("<I", len(data)) + data
    return pack("<Q", number) + string(color) + pack("<I", 1) + string(hobby)


def cases(name):
    program = target(name)[2]
    visits = name == "visits"
    space = 13 if visits else 344
    rent = LiteSVM().minimum_balance_for_rent_exemption(space)
    seed = b"page_visits" if visits else b"favorites"
    header = extra.discriminator("account:" + ("PageVisits" if visits else "Favorites"))
    discriminator = tag(ROUTES[name])

    def trial(label, *, actor=ACTOR, increments=0, number=17, color=b"red", hobby=b"ski",
              fault=None, late=False):
        user = actor.pubkey()
        pda, bump = Pubkey.find_program_address([seed, bytes(user)], program)
        key = STATE if fault == "address" else pda
        signer = fault != "unsigned"
        metas = [AccountMeta(user, signer, True), AccountMeta(key, False, True),
                 AccountMeta(SYSTEM, False, False)]
        args = b"" if visits else favorites(number, color, hobby)
        wire = discriminator + args
        if fault == "discriminator":
            wire = wire[:7] + bytes([wire[7] ^ 1]) + wire[8:]
        calls = [Instruction(program, wire, metas[:-1] if fault == "missing" else metas)]
        step = tag("increment_page_visits")
        for _ in range(increments):
            calls.append(Instruction(program, step, metas[:2]))
        if late:
            # The earlier CreateAccount CPI remains observable on rollback.
            calls.append(Instruction(program, step if visits else wire, metas[:1]))
        before = {user: Account(extra.CASH, b"", SYSTEM)}
        after = {}
        trace = ()
        if fault is None:
            payload = pack("<IQQ", 0, rent, space) + bytes(program)
            trace = ((0, 2, SYSTEM, (user, pda), payload),)
            if not late:
                state = pack("<IB", increments, bump) if visits else args
                after[user] = Account(extra.CASH-rent, b"", SYSTEM)
                after[pda] = Account(rent, (header + state).ljust(space, b"\0"), program)
        code, peer = {
            None: (None, None), "unsigned": (3, 3010), "address": (10, 2006),
            "missing": (1, 3005), "discriminator": (101, None), "utf8": (102, None),
        }["missing" if late else fault]
        return extra.Case(label, before, calls, after, code, peer, inner=trace,
                          additional_signers=() if user == extra.FUND or not signer else (actor,))

    yield trial("create")
    yield trial("different signer and PDA", actor=Keypair.from_seed(bytes([61])*32))
    yield trial("unsigned", fault="unsigned")
    yield trial("wrong PDA", fault="address")
    yield trial("missing system", fault="missing")
    yield trial("bad final discriminator byte", fault="discriminator")
    yield trial("rollback creation", late=True)
    if visits:
        yield trial("create then increment", increments=1)
        yield trial("create then increment twice", increments=2)
        yield trial("rollback creation and increment", increments=1, late=True)
    else:
        yield trial("zero and nonempty strings", number=0, color=b"tan", hobby=b"run")
        yield trial("maximum and nonempty strings", number=2**64-1, color=b"sky", hobby=b"art")
        yield trial("invalid color UTF-8", color=b"\xffed", fault="utf8")
        yield trial("invalid hobby UTF-8", hobby=b"ru\xff", fault="utf8")


def compare(name, peer):
    path, _, program = target(name)
    image, manifest, adapted = builds(name)
    # Reproduce the mapped ELF and policy through the CLI before scoring it.
    with TemporaryDirectory() as folder:
        output = Path(folder) / "build"
        routes = [str(tag(ROUTES[name])[0]) + "=" + str(HERE / (name + ".root"))]
        if name == "visits":
            routes.append("36=" + str(FOUNDATION / "transition_visits.root"))
        subprocess.run([sys.executable, "-B", str(HERE.parents[1] / "rootbit.py"), "bundle",
                        *routes, "--profile", build_profile.NAME, "--error-map",
                        HERE / (name + ".errors.json"), "-o", output], check=True)
        if (output / "program.so").read_bytes() != adapted:
            raise ValueError("mapped CLI bytes differ from the unified builder")
        mapped_manifest = json.loads((output / "manifest.json").read_bytes())
        if mapped_manifest["errors"] != ERRORS[name] or mapped_manifest["options"] != manifest["options"]:
            raise ValueError("unexpected mapped CLI policy")
    trials = list(cases(name))
    native = extra.compare_cases(path, program, image, peer, trials)
    mapped = [replace(case, error=case.peer_error, peer_error=None)
              if case.peer_error is not None else case for case in trials]
    translated = extra.compare_cases(path, program, adapted, peer, mapped)
    if translated["differences"] or len(translated["cases"]) != len(trials):
        raise ValueError("first-error adaptation drift")
    # Require the exact same transactions and inputs even across builds.
    def messages(report):
        return {c["name"]: (c["tx_sha256"], c["before_sha256"], c["after_sha256"])
                for c in report["cases"] + report["differences"]}
    if messages(native) != messages(translated) or len(messages(native)) != len(trials):
        raise ValueError("changed trial identity")
    native.update(build_manifest=manifest, adapted_errors=ERRORS[name],
                  mapped_manifest=mapped_manifest, adapted_sha256=sha256(adapted).hexdigest(),
                  adapted_cases=translated["cases"])
    print(name, len(trials), "signed cases,", len(native["cases"]), "exact CLI matches,",
          len(native["differences"]), "error number differences,", len(mapped), "exact with CLI --error-map")
    return native


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("elf-dir", "inventory", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    rows = extra.run_examples(ROUTES, target, compare, args.inventory, args.elf_dir)
    extra.save("anchor", rows, args.out, report="migration", description=(
        "Fresh PageVisits and Favorites PDAs. The table shows CLI results. The JSON also checks "
        "a CLI --error-map build with only the ABI error mapping changed on these same signed transactions. "
        "Anchor contains additional behavior. Neither binary size nor CU is a language ranking."))


if __name__ == "__main__":
    main()
