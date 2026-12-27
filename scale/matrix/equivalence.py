"""Match the checked compiler and historical finance ports on identical oracle rows."""
import argparse
import csv
import gzip
import json
from array import array
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from statistics import median
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.language import Program
from scale.matrix.comparison import ROOT, catalog

COMPARE = ROOT / "compare"
RAW_SHA = "52fb60dc2b86bf1c2479005841529475890083315dc9f3a9699d7cd2ca8013b1"
DASHBOARD_SHA = "276f0054a6c5e50bdb216f1d41c7fa84897c72e7f3705cd47a85d709c37a2ace"
SAMPLE_SHA = "b862bdfd5d8c6e7a1aabdbeadd734d91f68ed804e059256e018f80f24abead23"
# First synthetic and first broad-domain success per opcode from full.py --v34.
# case, op, nine arguments, six oracle outputs. Keep LF in the hashed payload.
SAMPLE = b"""0,1,16621833785,12336694369,300,184975596,11141402,0,0,0,0,1,498655013,313679417,1,0,0
1,1,1704339822287281589,17086692347499543970,3559,11262906035398811426,1699002855671991103,0,0,0,0,1,6081153806475087698,0,0,0,0
0,2,70516121320,235164736866,235164736866,335301597491448,0,0,0,0,0,1,100542999952282,0,0,0,0
1,2,5509878959245527042,6393940144257635028,4716663801544665012,16282803784192518080,0,0,0,0,0,1,14031454149382291549,1445366928849702728,0,0,0
0,3,94467745623469,78464689545725,0,0,20313336254444,4999999,5000,0,0,1,13829062874239,114704906887272,64635626671486,25391670318,50783320323
1,3,2819461208901560739,6314647539808341118,1446574639130256068,2577914300812987457,499136176922225744,197968831,6169,0,0,1,762885001295199732,3274184295580888300,5551762538513141386,33783045481918241,10630044760979942
0,4,6550126952816,47188210494712,0,0,554038529914,2500000,5000,0,0,1,3670906402480,7104165482730,43510403892227,2300066668,4600133337
1,4,8894017241886363743,3694065517744485098,109677047242772340,2907338634394146394,1198074684068437653,427854946,8985,0,0,1,443558470235278340,10092091925954801396,3185992014356265867,30182470396480188,34332562756460703
0,5,1352742071612,6974389191363,10869480815861,81932634751012,5948604459068,1,0,0,0,1,506365781707,925247793486,6974389191362,0,0
1,5,10779364982310590746,4336505051521197040,17203369677610883871,9501832017520573563,3701566850777285315,638842243100962767,0,0,0,1,1689344046215596118,7851380594035496902,4336505051521197040,0,0
0,6,42944242045840,97256502546695,23273575262095,64117377674702,0,0,0,0,0,1,65140012542107,15588068095957,0,0,0
1,6,6181871638903806397,12711038220092224431,13358656872937683313,8871702504071374652,5156484041530306086,8757030674003996949,0,0,0,1,8857150770976558611,9308416509544004966,0,0,0
0,7,26600553205,53327700307,0,0,0,0,0,0,0,1,484672789203110,26600553205,1330027660,25270525545,0
1,7,7946377167471422305,87036330831,0,0,0,0,0,0,0,1,782647000463441,87036330831,4351816541,82684514290,7946377080435091474
0,8,1,31783608,484,60,43655,1800000000,1800009300,52397,14622543,1,25017083,401454,25418537,4041853,0
1,8,2,558964950,20116,3943749202133756709,4013,6267647310314514011,12190546041299284833,13877220,8890984,1,334652315,17122011146,890000000,90500000,0
0,9,1800000000,86400,5245558773231,350584339447,49,1804143879,0,0,0,1,21723022727240,0,0,0,0
1,9,13699954160544110674,16603596015115190500,1919655262626936918,7030400516953855417,3273998065177717794,17378453813002966880,0,0,0,1,1919655262626936918,0,0,0,0
0,10,75166692826530,71948699287834,553685039477,534214335918,90910488880611,83771185571060,1713934979463,3454379262654,0,1,2130094163301,1970989067434,0,0,0
1,10,15325546842006237744,4284767990491778956,2615973324399997298,4208664165768911230,14628064756519189607,7103531748598584903,3500197797480382395,1113716086490625861,0,1,4216141361345550260,2910619123949596448,0,0,0
0,11,263200,165,263200,8055,2575,1,0,0,0,1,754475,21071225,0,0,0
1,11,8445481369894697006,2628284,15897119309307519561,8838701,1318088276,2,0,0,0,1,6928958083395424,23300713756937608,1,0,0
0,12,0,503374,111368285,262144,767866,2,0,0,0,1,503374,67108864,386524,396524,0
1,12,0,2890737814,1244840048,144384,4231814984719560969,30946,0,0,0,1,1400000,67108864,18446744073709551615,18446744073709551615,0
0,13,4,1,0,0,1,2847,744690,22534915,4557617,1,756485,6041244,0,0,0
1,13,2,10960,15842,8476,33,14379097186286262737,563170,39579538,10064712095466481802,1,173572337,6334601702,0,0,0
0,14,8284228,17966678,362904,895505,165,0,0,0,0,1,1,9179733,17966843,1258409,0
1,14,422252,31473152,9185782,3286091615,2161923424,0,0,0,0,1,0,3286513867,2193396576,3295277397,0
"""


def checked(data, digest, label):
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"unexpected {label} digest")
    return data


def references():
    data = catalog()
    dashboard = (ROOT / "docs/fused34.js").read_text().strip()
    checked(dashboard.encode(), DASHBOARD_SHA, "historical size table")
    groups = json.loads(dashboard.removeprefix("Object.assign(study,").removesuffix(");"))["full"]
    sizes = groups.pop("All operations")
    pins = {}
    for manifest in ("inputs.sha256", "fused34.sha256"):
        for line in (COMPARE / manifest).read_text().splitlines():
            digest, path = line.split(maxsplit=1)
            pins[path] = digest
    names = {p["archive_id"]: p["name"] for p in data["profiles"] if p["archive_id"]}
    peers = {}
    for key in data["archive"]["metrics"]:
        path = {"crust": "crust/bin/rootbit/full.so", "rattle": "bin/rattle/kernels.so"}.get(
            key, f"bin/{key}/full.so")
        peers[key] = dict(name=names[key], size=sizes[key]["bytes"], sha256=pins[path], path=path)
    if len(groups) != 14 or set(peers) != set(sizes) or pins["full.csv"] != data["archive"]["inputs_sha256"]:
        raise ValueError("inconsistent historical comparison")
    return list(groups), peers, pins["full.csv"]


def archive(peers, count):
    raw = checked((COMPARE / "fused34.csv.gz").read_bytes(), RAW_SHA, "paired CU")
    costs = {key: array("I") for key in peers}
    with gzip.open(BytesIO(raw), "rt", encoding="ascii") as stream:
        rows = csv.DictReader(stream)
        for op in range(1, 15):
            for case in range(10000):
                row = next(rows, None)
                if not row or (int(row["operation"]), int(row["case"])) != (op, case):
                    raise ValueError("unpaired historical CU")
                if case < count:
                    for key, values in costs.items():
                        values.append(int(row[key]))
        if next(rows, None) or any(min(v) <= 0 for v in costs.values()):
            raise ValueError("invalid historical measurements")
    return costs


# The archived source predates checked integers. Keep the full dispatcher and
# replace only its four legacy intrinsics with checked Rootbit functions.
CHECKED_HELPERS = """checked integers
fn ratio(x:u64,y:u64,z:u64) -> u64 = u64(u128(x)*u128(y)/u128(z))
fn ratio_up(x:u64,y:u64,z:u64) -> u64 = u64((u128(x)*u128(y)+(u128(z)-1))/u128(z))
fn ratio_strict(x:u64,y:u64,z:u64) -> u64 = u64((u128(x)*u128(y)-1)/u128(z))
fn scaled_power(x:u64,y:u64) -> u64
    var product:u64 = 1000000000000000000
    var factor:u64 = x
    var remaining:u64 = y
    require remaining <= 65535
    for bit in 0..16
        if remaining == 0
            break
        end
        if remaining % 2 == 1
            product = ratio(product,factor,1000000000000000000)
        end
        factor = ratio(factor,factor,1000000000000000000)
        remaining = remaining/2
    done
    return product
endfn
"""


def typed_source(source):
    checked(source.encode(), "c9bbbb12ca37bd2398545a74ed3cfb06addf8866fa3c0aa3512a56e8958a4093",
            "finance source")
    program, body = source.split("\n", 1)
    return program + "\n" + CHECKED_HELPERS + body.replace("muldiv", "ratio").replace("pow_scaled", "scaled_power")


def images(source, typed, peers, artifacts):
    blob = ir.encode(source)
    # Rebuild the 3.4 control with exactly the recipe used by tests/test_v34.py.
    c = Compiler(Program(blob))
    c.fused = c.compact_wide = c.precision = c.tuned = c.global_alloc = True
    c.adaptive = c.compact_errors = c.paired = c.live_alloc = True
    yield "rootbit", "Rootbit 3.4 calibration", checked(c.build()[0], peers["rootbit"]["sha256"], "calibration")
    yield "legacy", "Rootbit v4 legacy syntax", compile_program(blob, compact_math=True, register_alloc=True)[0]
    blob = ir.encode(typed)
    if not Program(blob).checked_integers:
        raise ValueError("typed comparison requires checked integers")
    for key, enabled in (("control", False), ("current", True)):
        image = compile_program(blob, compact_math=True, register_alloc=True, typed_ranges=enabled)[0]
        yield key, "Rootbit v4 ranges " + ("on" if enabled else "off"), image
    if artifacts is not None:
        for key, peer in peers.items():
            if key != "rootbit":
                image = (artifacts / peer["path"]).read_bytes()
                yield key, peer["name"], checked(image, peer["sha256"], key)


def simulate(key, image, payload, count):
    # Match suite/harness/src/bin/decisions.rs, including native framework tags.
    pid, payer, state = (Pubkey.from_bytes(bytes([i]) * 32) for i in (42, 33, 34))
    tag = b"\x01" if key in ("quasar", "typesol") else b""
    header = pack("<Q", 42) if tag or key == "anchor" else b""
    vm = LiteSVM().with_sigverify(False)
    vm.airdrop(payer, 10**9)
    vm.add_program(pid, image)
    vm.set_account(state, Account(10**7, header + b"\xff" * 48, pid, False, 2**64 - 1))
    blockhash = vm.latest_blockhash()
    accounts = [AccountMeta(state, False, True)]
    costs = array("I")
    for index, line in enumerate(BytesIO(payload)):
        case, op, *words = map(int, line.split(b","))
        if (op, case) != (index // count + 1, index % count) or len(words) != 15 or words[9] != 1:
            raise ValueError(f"wrong input pair {op}/{case}")
        ix = Instruction(pid, tag + pack("<10Q", op, *words[:9]), accounts)
        tx = Transaction.new_unsigned(Message.new_with_blockhash([ix], payer, blockhash))
        result = vm.simulate_transaction(tx)
        if isinstance(result, FailedTransactionMetadata):
            raise ValueError(f"{key} rejected {op}/{case}: {result.err()}")
        account = dict(result.post_accounts())[state]
        meta = result.meta()
        if (account.data != header + pack("<6Q", *words[9:]) or account.owner != pid
                or account.lamports != 10**7 or account.executable or any(meta.inner_instructions())):
            raise ValueError(f"{key} wrong effects on {op}/{case}")
        costs.append(meta.compute_units_consumed())
    if len(costs) != 14 * count or min(costs) <= 0:
        raise ValueError("incomplete replay")
    return costs


def rejections(image):
    """Exercise the checked pair separately, including a trap after an output store."""
    pid, payer, state = (Pubkey.from_bytes(bytes([i]) * 32) for i in (42, 33, 34))
    vm = LiteSVM().with_sigverify(False).with_transaction_history(0)
    vm.airdrop(payer, 10**9)
    vm.add_program(pid, image)
    initial = Account(10**7, b"\xff" * 48, pid, False, 2**64 - 1)
    vm.set_account(state, initial)
    cases = {"low opcode": ((0,), 13), "high opcode": ((15,), 13),
             "wallet minimum": ((1, 0, 1, 100), 13), "swap rate": ((3, 1, 1), 13),
             "second vault underflow": ((10, 9, 1, 1, 1, 0, 1), 11)}
    records = {}
    for name, (words, code) in cases.items():
        data = pack("<10Q", *words, *([0] * (10 - len(words))))
        ix = Instruction(pid, data, [AccountMeta(state, False, True)])
        tx = Transaction.new_unsigned(Message.new_with_blockhash([ix], payer, vm.latest_blockhash()))
        result = vm.send_transaction(tx)
        if not isinstance(result, FailedTransactionMetadata):
            raise ValueError(f"accepted {name}")
        err = result.err()
        if (not isinstance(err, TransactionErrorInstructionError) or err.index != 0
                or not isinstance(err.err, InstructionErrorCustom) or err.err.code != code
                or vm.get_account(state) != initial or any(result.meta().inner_instructions())):
            raise ValueError(f"wrong error or rollback on {name}")
        records[name] = dict(code=code, cu=result.meta().compute_units_consumed())
    return records


def metrics(current, other):
    ordered = sorted(other)
    n = len(ordered)
    wins = sum(x < y for x, y in zip(current, other, strict=True))
    losses = sum(x > y for x, y in zip(current, other))
    return dict(cases=n, mean=round(sum(other) / n, 6), median=median(ordered),
                p95=ordered[(95 * n - 1) // 100], maximum=ordered[-1],
                current_wins=wins, ties=n - wins - losses, current_losses=losses,
                max_increase=max(0, max(x - y for x, y in zip(current, other))))


def equivalent(vectors=None, artifacts=None):
    labels, peers, full_sha = references()
    count, digest = (2, SAMPLE_SHA) if vectors is None else (10000, full_sha)
    payload = checked(SAMPLE if vectors is None else vectors.read_bytes(), digest, "oracle input")
    if vectors is not None:
        subset = b"".join(row for row in BytesIO(payload) if row.startswith((b"0,", b"1,")))
        if subset != SAMPLE:
            raise ValueError("smoke sample differs from the full oracle corpus")
    historical = archive(peers, count)
    source = (COMPARE / "full.root").read_text()
    typed = typed_source(source)
    live, costs = {}, {}
    for key, name, image in images(source, typed, peers, artifacts):
        costs[key] = simulate(key, image, payload, count)
        if key in historical and costs[key] != historical[key]:
            raise ValueError(f"{key} CU calibration differs from the archive")
        live[key] = dict(name=name, size=len(image), sha256=sha256(image).hexdigest())
        if key in ("control", "current"):
            live[key]["rejections"] = rejections(image)
    current = costs["current"]
    # Keep the denominator observable. The pinned fee schedule reaches
    # scaled_power only in mode 2 with a nonzero interval, even for k=0.
    power_cases = []
    for i, row in enumerate(BytesIO(payload)):
        _, op, mode, _, _, interval, *_ = map(int, row.split(b","))
        if op == 8 and mode == 2 and interval:
            power_cases.append(i)
    if vectors is not None and len(power_cases) != 3259:
        raise ValueError("changed fixed precision corpus")
    power = {k: metrics([current[i] for i in power_cases], [values[i] for i in power_cases])
             for k, values in costs.items() if power_cases}
    for profiles, measurements in ((live, costs), (peers, historical)):
        for key, profile in profiles.items():
            values = measurements[key]
            profile["aggregate"] = metrics(current, values)
            profile["operations"] = {
                name: metrics(current[i:i + count], values[i:i + count])
                for name, i in zip(labels, range(0, len(values), count), strict=True)}
    return dict(scope="14 arithmetic operations, successful simulations only", solders=version("solders"),
                cases_per_operation=count, inputs_sha256=digest, archive_inputs_sha256=full_sha,
                archive_cu_sha256=RAW_SHA, source_sha256=sha256(typed.encode()).hexdigest(),
                legacy_source_sha256=sha256(source.encode()).hexdigest(),
                live=live, historical=peers, power_schedule=power)


def markdown(report):
    n = report["cases_per_operation"]
    lines = ["# Paired arithmetic replay", "",
             f"{14*n:,} oracle successes per build, {n:,} per operation. "
             "These cases are separate from the 50-program matrix. "
             "Counts show when Rootbit v4 with ranges used less, equal or more CU than each row. "
             "Rejected controls are separate and cover only the two checked v4 profiles.",
             "", "Both v4 range profiles use checked integer helpers for wide arithmetic. "
             "The legacy source uses dedicated intrinsics. Compare ranges off and on to isolate this pass.",
             "", "The 3.4 control reproduced the archived ELF and every selected CU value. "
             "Historical entries are prior observations on the matching case IDs. "
             "Only entries in the live table ran in this job.", ""]
    for title, profiles in (("Live", report["live"]), ("Historical", report["historical"])):
        lines += [f"## {title}", "",
                  "| Build | ELF bytes | Mean CU | Median | p95 | Max | Less | Equal | More |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for p in profiles.values():
            a = p["aggregate"]
            lines.append(f"| {p['name']} | {p['size']} | {a['mean']:.3f} | {a['median']} | {a['p95']} | "
                         f"{a['maximum']} | {a['current_wins']} | {a['ties']} | {a['current_losses']} |")
        lines.append("")
    if report["power_schedule"]:
        lines += ["## Fixed precision fee schedule", "",
                  "Successful mode 2 cases with a positive interval. Includes zero periods. "
                  "CU covers the entire instruction. These cases also appear in the aggregate.", "",
                  "| Live build | Cases | Mean CU | p95 | Max |",
                  "|---|---:|---:|---:|---:|"]
        for key, row in report["power_schedule"].items():
            lines.append(f"| {report['live'][key]['name']} | {row['cases']} | {row['mean']:.3f} | "
                         f"{row['p95']} | {row['maximum']} |")
        lines.append("")
    lines += ["## Mean CU by operation", "",
              "| Operation | v4 off | v4 on | Rust archive | C archive | Crust archive |",
              "|---|---:|---:|---:|---:|---:|"]
    profiles = [report["live"][k] for k in ("control", "current")]
    profiles += [report["historical"][k] for k in ("rust", "c", "crust")]
    for name in profiles[0]["operations"]:
        cells = [f"{p['operations'][name]['mean']:.3f}" for p in profiles]
        lines.append("| " + " | ".join([name, *cells]) + " |")
    lines += ["", "## Checked v4 errors and rollback", "",
              "| Rejected case | Error | CU off | CU on |", "|---|---:|---:|---:|"]
    for name, before in report["live"]["control"]["rejections"].items():
        after = report["live"]["current"]["rejections"][name]
        lines.append(f"| {name} | {before['code']} | {before['cu']} | {after['cu']} |")
    lines += ["", f"Input SHA-256 `{report['inputs_sha256']}`. "
              "See equivalence.json for ELF hashes, paired counts and distributions by operation.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vectors", type=Path, help="full.csv from the 3.4 replay")
    parser.add_argument("--artifacts", type=Path, help="prepared 3.4 replay directory with all pinned peers")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = equivalent(args.vectors, args.artifacts)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "equivalence.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        (args.out / "equivalence.md").write_text(markdown(result), encoding="utf-8")
    else:
        print(markdown(result))
