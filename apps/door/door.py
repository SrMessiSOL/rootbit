"""Run the Door ELF and its generated client with temporary signers in LiteSVM."""
import argparse
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack, unpack
import subprocess
from urllib.parse import urlsplit

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError


ROOT = Path(__file__).resolve().parent
NAMES = ("Mara Vega", "Leo Cruz", "Inés Sol")
PHASES = ("free", "reserved", "admitted")
ACTIONS = ("reserve", "cancel", "admit")
SUCCESS = ("Place reserved.", "Reservation canceled.", "Guest admitted.")
ERRORS = {
    3: "The required signer is missing.",
    7201: "Only the ticket holder can manage this reservation.",
    7202: "Only the gate attendant can admit a guest.",
    7203: "This guest already has a reservation.",
    7204: "The venue is full.",
    7205: "This guest has no reservation.",
    7206: "This guest is already inside.",
    7207: "Venue state changed. Refresh and try again.",
    7208: "This ticket belongs to another venue.",
}
PROGRAM, VENUE, OTHER, *TICKETS = [Pubkey.from_bytes(bytes([n]) * 32) for n in range(121, 127)]
CAPACITY = 2
CASH = 100_000_000


def require(ok, message):
    if not ok:
        raise ValueError(message)


def venue_bytes(gate, phases, revision):
    return bytes(gate) + pack("<QQQQ", CAPACITY, phases.count(1), phases.count(2), revision)


def ticket_bytes(holder, value):
    return bytes(VENUE) + bytes(holder) + pack("<Q", value)


def client(requests):
    result = subprocess.run(["node", "client.ts"], cwd=ROOT, input=json.dumps(requests).encode(),
                            stdout=subprocess.PIPE, check=True, timeout=25)
    return json.loads(result.stdout)


class Door:
    def __init__(self, image, *, fixture=False):
        # Only the evidence run uses reproducible public test seeds.
        self.payer, self.gate, *self.guests = [
            Keypair.from_seed(bytes([n]) * 32) if fixture else Keypair() for n in range(131, 136)]
        self.digest = sha256(image).hexdigest()
        self.history = []
        # Retrying the same rejected request must reach the program again.
        self.vm = LiteSVM().with_transaction_history(0)
        self.vm.add_program(PROGRAM, image)
        for key in [self.payer, self.gate, *self.guests]:
            self.vm.set_account(key.pubkey(), Account(CASH, b"", Pubkey.default()))
        for key in (VENUE, OTHER):
            data = venue_bytes(self.gate.pubkey(), [0] * len(NAMES), 0)
            self.vm.set_account(key, Account(CASH, data, PROGRAM))
        for key, guest in zip(TICKETS, self.guests, strict=True):
            self.vm.set_account(key, Account(CASH, ticket_bytes(guest.pubkey(), 0), PROGRAM))

    def snapshot(self):
        # Decode committed bytes on every read. Demand agreement with the individual tickets.
        _, capacity, reserved, admitted, revision = unpack("<32sQQQQ", self.vm.get_account(VENUE).data)
        phases = [unpack("<32s32sQ", self.vm.get_account(key).data)[2] for key in TICKETS]
        require(capacity == CAPACITY and reserved + admitted <= capacity, "capacity mismatch")
        require((phases.count(1), phases.count(2)) == (reserved, admitted), "ticket mismatch")
        guests = [dict(id=i, name=name, status=PHASES[phases[i]]) for i, name in enumerate(NAMES)]
        return dict(capacity=capacity, reserved=reserved, admitted=admitted, revision=revision,
                    available=capacity - reserved - admitted, guests=guests, history=self.history[:],
                    elf_sha256=self.digest, program=str(PROGRAM))

    def transact(self, steps, control=None, *, supplied_revision=None):
        before = self.snapshot()
        revision = before["revision"]
        wire_revision = revision if supplied_revision is None else supplied_revision
        phases = [PHASES.index(row["status"]) for row in before["guests"]]
        signers = {self.payer.pubkey(): self.payer}
        requests = []
        for offset, (action, i) in enumerate(steps):
            actor = self.gate if action == "admit" else self.guests[i]
            if control == "wrong signer":
                actor = self.guests[(i + 1) % len(NAMES)]
            if control != "unsigned":
                signers[actor.pubkey()] = actor
            venue = OTHER if control == "other venue" else VENUE
            accounts = dict(actor=str(actor.pubkey()), venue=str(venue), ticket=str(TICKETS[i]))
            requests.append(dict(action=action, program=str(PROGRAM), accounts=accounts,
                                 revision=str(wire_revision + offset)))

        instructions = []
        for req, wire in zip(requests, client(requests), strict=True):
            # Independently specify the entire ABI including the Kit role numbers.
            payload = pack("<BQ", ACTIONS.index(req["action"]), int(req["revision"]))
            ordered = [[key, role] for key, role in zip(req["accounts"].values(), (2, 1, 1), strict=True)]
            require(wire == dict(program=str(PROGRAM), accounts=ordered, data=payload.hex()),
                    "generated client disagrees with Door ABI")
            metas = [AccountMeta(Pubkey.from_string(key), role == 2 and control != "unsigned", role == 1)
                     for key, role in wire["accounts"]]
            instructions.append(Instruction(PROGRAM, bytes.fromhex(wire["data"]), metas))

        tx = Transaction.new_signed_with_payer(instructions, self.payer.pubkey(),
                                               list(signers.values()), self.vm.latest_blockhash())
        tx.verify()
        tracked = [PROGRAM, VENUE, OTHER, *TICKETS, *[a.pubkey() for a in (self.gate, *self.guests)]]
        expected = {k: self.vm.get_account(k) for k in tracked}
        initial_cash = self.vm.get_balance(self.payer.pubkey())
        result = self.vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        meta = result.meta() if failed else result
        code, index = None, None
        if failed:
            error = result.err()
            require(isinstance(error, TransactionErrorInstructionError) and 0 <= error.index < len(steps)
                    and isinstance(error.err, InstructionErrorCustom) and error.err.code in ERRORS, str(error))
            index, code = error.index, error.err.code
        else:
            for action, i in steps:
                phases[i] = {"reserve": 1, "cancel": 0, "admit": 2}[action]
                data = ticket_bytes(self.guests[i].pubkey(), phases[i])
                expected[TICKETS[i]] = Account(CASH, data, PROGRAM)
            data = venue_bytes(self.gate.pubkey(), phases, revision + len(steps))
            expected[VENUE] = Account(CASH, data, PROGRAM)
        fee = meta.fee()
        require(fee == 5000 * len(signers) and not any(meta.inner_instructions()), "fee or CPI mismatch")
        require(self.vm.get_account(self.payer.pubkey()) == Account(initial_cash - fee, b"", Pubkey.default()),
                "payer mismatch")
        for key, account in expected.items():
            require(self.vm.get_account(key) == account, f"unexpected account effects at {key}")
        action, i = steps[index if failed else -1]
        record = dict(action=action, id=i, ok=not failed, error=code, failed_instruction=index,
                      requested_revision=wire_revision,
                      message=ERRORS[code] if failed else SUCCESS[ACTIONS.index(action)],
                      signature=str(tx.signatures[0]), fee=fee, cu=meta.compute_units_consumed(),
                      transaction_sha256=sha256(bytes(tx)).hexdigest())
        self.history = [record, *self.history[:19]]
        return self.snapshot()


def check(image, output, doctor):
    # Each row fixes the first failing instruction, status and all three final phases.
    reserve, cancel, admit = ("reserve", 0), ("cancel", 0), ("admit", 0)
    cases = [
        ([reserve], "unsigned", (0, 3), "000"),
        ([reserve], "wrong signer", (0, 7201), "000"),
        ([reserve], "other venue", (0, 7208), "000"),
        ([admit], None, (0, 7205), "000"),
        ([reserve], None, None, "100"),
        ([reserve], None, (0, 7203), "100"),
        ([cancel], "wrong signer", (0, 7201), "100"),
        ([admit], "wrong signer", (0, 7202), "100"),
        ([cancel], "stale", (0, 7207), "100"),
        # Either guest fits alone. Only the first reservation fills the last place.
        ([("reserve", 1), ("reserve", 2)], None, (1, 7204), "100"),
        ([("reserve", 1)], None, None, "110"),
        ([("reserve", 2)], None, (0, 7204), "110"),
        ([cancel], None, None, "010"),
        ([("reserve", 2)], None, None, "011"),
        ([("admit", 1)], None, None, "021"),
        ([("admit", 1)], None, (0, 7206), "021"),
        ([("cancel", 1)], None, (0, 7206), "021"),
        ([("admit", 2)], None, None, "022"),
        ([reserve], None, (0, 7204), "022"),
    ]
    bank = Door(image, fixture=True)
    rows = []
    for steps, control, error, phases in cases:
        state = bank.transact(steps, control, supplied_revision=0 if control == "stale" else None)
        row = state["history"][0]
        actual = (row["failed_instruction"], row["error"]) if not row["ok"] else None
        require(actual == error, f"{steps} under {control}: expected {error}, saw {actual}")
        statuses = "".join(str(PHASES.index(g["status"])) for g in state["guests"])
        require(statuses == phases, f"{steps} expected phases {phases}, saw {statuses}")
        rows.append(dict(row, steps=steps, control=control, phases=statuses, revision=state["revision"]))
    report = dict(program=str(PROGRAM), elf_sha256=bank.digest, elf_bytes=len(image),
                  profile="experimental", preview_commit=doctor["preview_commit"],
                  solders=version("solders"), cases=rows)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(f"Door verified {len(rows)} signed transactions on {bank.digest}. "
          f"{sum(r['ok'] for r in rows)} succeeded and {sum(not r['ok'] for r in rows)} failed as expected.")


def serve(image, port):
    bank = Door(image)
    web = ROOT / "web"
    assets = {"/" + p.name: p for p in web.iterdir() if p.is_file() and not p.is_symlink()}
    assets["/"] = assets["/index.html"]
    mime = {".html": "text/html", ".css": "text/css", ".js": "text/javascript",
            ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png"}

    class Handler(BaseHTTPRequestHandler):
        timeout = 1  # Close unused browser preconnections on the single-session server.

        def allowed(self, post=False):
            host = f"127.0.0.1:{self.server.server_port}"
            return (self.headers.get_all("Host") == [host] and
                    (not post or self.headers.get_all("Origin") == ["http://" + host]))

        def reply(self, data, status=200, kind="application/json"):
            body = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.allowed():
                return self.reply({"error": "Use the loopback URL."}, 403)
            path = urlsplit(self.path).path
            if path == "/api":
                return self.reply(bank.snapshot())
            asset = assets.get(path)
            if not asset or asset.suffix not in mime:
                return self.reply({"error": "Not found."}, 404)
            self.reply(asset.read_bytes(), kind=mime[asset.suffix])

        def do_POST(self):
            nonlocal bank
            if self.path != "/api" or not self.allowed(post=True):
                return self.reply({"error": "Use the app on this machine."}, 403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < size <= 512:
                    raise ValueError()
                args = json.loads(self.rfile.read(size))
                if not isinstance(args, dict):
                    raise ValueError()
                if args != {"action": "reset"} and (
                        args.keys() != {"action", "id", "revision"} or args["action"] not in ACTIONS or
                        type(args["id"]) is not int or args["id"] not in range(len(NAMES)) or
                        type(args["revision"]) is not int or not 0 <= args["revision"] < 2 ** 64):
                    raise ValueError()
            except ValueError:
                return self.reply({"error": "Invalid action, guest or revision."}, 400)
            if args["action"] == "reset":
                bank = Door(image)
                return self.reply(bank.snapshot())
            self.reply(bank.transact([(args["action"], args["id"])], supplied_revision=args["revision"]))

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Door is ready at http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("check").add_argument("report", type=Path)
    commands.add_parser("serve").add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    doctor = json.loads(subprocess.check_output(["rootbit", "doctor", "--json"], cwd=ROOT))
    require(doctor["preview_commit"] and doctor["profile"] == "experimental", "Install the Preview first")
    subprocess.run(["rootbit", "bundle", "--check"], cwd=ROOT, check=True)
    image = (ROOT / "build/program.so").read_bytes()
    if args.mode == "check":
        check(image, args.report, doctor)
    else:
        serve(image, args.port)


if __name__ == "__main__":
    main()
