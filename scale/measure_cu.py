from run_settlement import *
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb.dispatch import bundle
from rb.compiler import Compiler
from rb.language import Program
from rb import ir

swap = (out / "settle_swap.root").read_text()
liq = (out / "liquidity.root").read_text()
with (out / "cu.csv").open("w", newline="") as file:
    w = csv.writer(file, lineterminator="\n")
    w.writerow(["implementation", "stage", "cu", "calls"])
    for lang in ["rootbit", "rust", "anchor"]:
        for step, stop in [
            ("entry", "pda authority"),
            ("checks", "require amount >"),
            ("math", "invoke(spl"),
            ("all", None),
        ]:
            if lang == "rootbit":
                if stop:
                    snippet = swap.split(stop)[0] + "accept\n"
                    binary = bundle([(1, snippet), (2, liq), (3, liq)])
                else:
                    binary = (out / "pool.so").read_bytes()
            else:
                binary = (
                    out / (("probe-" + step if stop else "live") + "-" + lang + ".so")
                ).read_bytes()
            vm = LiteSVM().with_transaction_history(0)
            vm.add_program(program, binary)
            vm.set_account(trader, Account(10**9, b"", SYSTEM))
            raw = (
                bytes([1, 1, bump])
                + b"".join(map(bytes, [token, left, right, lp, ma, mb, fee_key]))
                + struct.pack("<8Q", 25, 10000, 0, 0, 0, 0, 0, 0)
                + bytes(33)
            )
            vm.set_account(pool, Account(10**7, raw, program))
            accounts = [source, left, right, dest]
            for k, m, a, q in [
                (source, ma, trader, 20000),
                (left, ma, authority, 100000),
                (right, mb, authority, 200000),
                (dest, mb, trader, 0),
            ]:
                vm.set_account(
                    k,
                    Account(
                        10**7,
                        bytes(m) + bytes(a) + u(q) + bytes(36) + bytes([1]) + bytes(56),
                        token,
                    ),
                )
            metas = [
                Meta(k, k == trader, k in accounts)
                for k in [pool, authority, trader, *accounts, token]
            ]
            ix = Instruction(program, b"\x01" + u(1000) + u(1) + bytes(1), metas)
            res = vm.send_transaction(
                Transaction.new_signed_with_payer([ix], trader, [payer], vm.latest_blockhash())
            )
            if isinstance(res, FailedTransactionMetadata):
                raise ValueError((lang, step, res.meta().logs()))
            calls = res.logs().count(f"Program {token} invoke [2]")
            assert calls == (0 if stop else 2)
            assert read(vm.get_account(dest).data) == (0 if stop else 1976)
            print(lang, step, res.compute_units_consumed())
            w.writerow([lang, step, res.compute_units_consumed(), calls])
