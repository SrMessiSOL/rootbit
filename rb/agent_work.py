"""One bounded compiler request. No user-supplied paths, processes or prebuilt binaries."""
from base64 import b64encode
from hashlib import sha256
import json
import sys

from . import __version__, client, ir
from .compiler import Compiler
from .language import Program
from .profile import analyze


def run(action, source, profile=None, **args):
    if action == "bundle":
        from .bundle_cli import build
        image, report = build(json.loads(source), profile, errors=args.get("errors"))
        if args["include_elf"]:
            report["elf_base64"] = b64encode(image).decode("ascii")
        return report
    metadata = {}
    if profile is None:
        blob = ir.encode(source, metadata)
        compiler = Compiler(Program(blob))
    else:
        from .build_profile import manifest, prepare
        blob, compiler = prepare(source, metadata, profile)
    elf, _ = compiler.build(verify_all=action == "verify")
    report = dict(ok=True, version=__version__, ir_sha256=sha256(blob).hexdigest(),
                  elf_sha256=sha256(elf).hexdigest(), elf_bytes=len(elf))
    if profile is not None:
        report["build_manifest"] = manifest(blob, compiler, metadata, elf)
    if action == "compile":
        report["static_profile"] = analyze(compiler)
        if args["include_elf"]:
            report["elf_base64"] = b64encode(elf).decode("ascii")
    elif action == "verify":
        if not compiler.verification or compiler.verification.get("status") != "proved":
            raise ValueError("No discharged verification obligations")
        report.update(verification=compiler.verification, scope="IR properties")
    elif action == "certify":
        from .checks.promise_spec import match_layout, parse
        from .checks.promises import establish
        if profile != "experimental" or args["expected_elf_sha256"] != report["elf_sha256"]:
            raise ValueError("ELF digest differs from the requested experimental build")
        raw = args["promise"].encode()
        # Only the caller's inline program is compiled. Never resolve the
        # source label from a promise as a local path or module.
        _, layout, statements = parse(raw)
        program = Program(blob)
        sizes, views, tails, words = match_layout(program, layout)
        proof = establish(program, elf, statements, metadata_sizes=sizes, read_views=views,
                          tails=tails, word_views=words)
        report.update(verification=proof, ok=proof["status"] == "proved",
                      scope="ELF under the declared fixed ABI", promise_sha256=sha256(raw).hexdigest())
    elif action == "client":
        abi = client.interface(compiler.p, metadata)
        report.update(abi=abi, typescript=client.typed(abi, False))
    elif action == "simulate_spl":
        from .agent_spl import simulate
        report.update(simulate(compiler.p, elf, args["amounts"]))
    elif action in ("simulate", "simulate_batch"):
        from .agent_vm import simulate, simulate_batch
        if metadata.get("arrays") or metadata.get("integerFields"):
            raise ValueError("Simulation needs plain scalar u8 or u64 fields")
        execute, key = (simulate_batch, "instructions") if action == "simulate_batch" else (simulate, "inputs")
        report.update(execute(compiler, elf, args[key], args["accounts"],
                              field_encoding=args.get("field_encoding", "integer")))
    else:
        raise ValueError("Unknown compiler operation")
    return report


def main():
    if sys.platform == "linux":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (15, 16))
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    request = json.load(sys.stdin.buffer)
    try:
        response = run(**request)
    except (ValueError, ArithmeticError, SyntaxError, RecursionError, LookupError, TypeError) as exc:
        response = {"ok": False, "error": str(exc)[:1024]}
        if request["action"] in ("verify", "certify"):
            scope = "IR properties" if request["action"] == "verify" else "ELF under the declared fixed ABI"
            response.update(scope=scope, verification=getattr(
                exc, "result", {"status": "inconclusive", "reason": response["error"]}))
    payload = json.dumps(response, allow_nan=False)
    if len(payload) > 256 * 1024:
        payload = json.dumps({"ok": False, "error": "Result exceeds 256 KiB"})
    print(payload)
