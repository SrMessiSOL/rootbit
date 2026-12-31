#!/usr/bin/env python3
import argparse
from pathlib import Path
from rb.codec import MAGIC
from rb import __version__, ir
from rb.compiler import Compiler
from rb.language import Program
from rb.profile import analyze, enforce_budget
import json
from rb import legacy, project, registry, client
import sys

def main():
    if sys.argv[1:2] == ["doctor"]:
        from rb.doctor import run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["bundle"]:
        from rb.bundle_cli import run
        return run(sys.argv[2:])
    if sys.argv[1:] == ["mcp"]:
        from rb.agent_server import serve
        return serve()
    if sys.argv[1:2] == ["certify"]:
        from rb.checks.promises import run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["effects"]:
        from rb.checks.effect_cli import run
        return run(sys.argv[2:])
    if sys.argv[1:2] in (["fmt"], ["lint"]):
        from rb.style import run
        raise SystemExit(run(sys.argv[1:]))
    if sys.argv[1:]==["lsp"]:
        from rb.lsp import serve
        return serve()
    if sys.argv[1:]==["play"]:
        from rb.play import serve
        return serve()
    if sys.argv[1:2] and sys.argv[1] in ("test","debug","trace","template","restore","devnet","audit-deps"):
        from rb.dev import run
        try:return run(sys.argv[1:])
        except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:raise SystemExit(str(exc))
    if sys.argv[1:] == ["verify-wide"]:
        try:
            from rb.wideproof import prove
        except ModuleNotFoundError as exc:
            if exc.name != "z3":
                raise
            raise SystemExit("verify-wide requires z3-solver==4.13.4.0") from exc
        print(json.dumps(prove(),indent=2))
        return
    commands=("verify","packages","install","new","add","remove","deps","build","check")
    cmd=sys.argv[1] if len(sys.argv)>1 and sys.argv[1] in commands else None
    parser = argparse.ArgumentParser(description=f"Rootbit {__version__} direct sBPFv3 compiler. Commands: doctor, mcp, bundle TAG=FILE.root, test, debug, trace, template, devnet, restore, audit-deps, verify FILE, verify-wide, effects RECIPE, certify CONTRACT, packages, install NAME@VERSION, new DIR, add LIB.root, remove NAME, deps, build [FILE], check [FILE]")
    parser.add_argument("--version", action="version",version=f"Rootbit {__version__}")
    parser.add_argument("--profile", choices=["experimental"],
                        help="use the shared experimental source build profile")
    parser.add_argument("src", type=Path, nargs="?" if cmd in ("build","check","deps","packages") else None,default=Path("src/main.root"))
    parser.add_argument("--compact-errors",action="store_true",help="merge built-in failure codes into status 1")
    parser.add_argument("--fast-returns",action=argparse.BooleanOptionalAction,default=None,help="inline success exits in optimized fixed-layout arithmetic programs with wide helpers")
    parser.add_argument("--live-alloc", action="store_true", help="reuse live registers in optimized compact builds")
    parser.add_argument("--pair-ratios",action="store_true",help="enable paired ratio lowering with live allocation and compact errors")
    parser.add_argument("--adaptive",action="store_true",help="enable cost-directed dispatch and paired ratios")
    parser.add_argument("--global-alloc", action="store_true", help="enable adaptive lowering and global register reuse")
    parser.add_argument("--tuned",action="store_true",help="enable global allocation, selective loads and narrow arithmetic")
    parser.add_argument("--precision",action="store_true",help="specialize exact wide arithmetic on bounded operands")
    parser.add_argument("--compact-wide",action="store_true",help="optimize wide divisions and register lifetimes")
    parser.add_argument("--range-opt",action="store_true",help="experimental spill promotion for fused builds")
    parser.add_argument("--path-bounds", action="store_true", help="experiment with scalar bounds at control-flow joins")
    parser.add_argument("--bounded-ratios", action="store_true", help="use certified bounded ratios with --path-bounds")
    parser.add_argument("--relational-bounds", action="store_true",
                        help="experiment with SMT-proved relational checked arithmetic (requires --optimize-checked)")
    parser.add_argument("--compact-ratios", action="store_true",
                        help="use zero-extended low words in the shared wide ratio helper")
    parser.add_argument("--fused",action="store_true",help="use quotient scaling and fused register allocation")
    parser.add_argument("--native-loops", action="store_true", help="use bounded native loops for short source ranges")
    parser.add_argument("--optimize-checked", action="store_true",
                        help="use typed ranges, compact arithmetic and register allocation for checked integers")
    parser.add_argument("--fixed-layout", action="store_true",
                        help="fold proven fixed account offsets with --optimize-checked")
    parser.add_argument("--scalar-cleanup", action="store_true",
                        help="experimental removal of dead or redundant scalar register writes")
    parser.add_argument("--no-specialize",action="store_true",help="disable bounded ratio and dispatch specializations")
    parser.add_argument("--short-power",action=argparse.BooleanOptionalAction,default=None,help="exit scaled powers when the remaining factor rounds to zero")
    parser.add_argument("--equivalence",action="store_true",help="prove linked scalar branches and settlement kernels before and after late optimization")
    parser.add_argument("--cpi-spec",type=Path,help="pin custom CPI interface for verification")
    parser.add_argument("--against",type=Path,help="require an exact match with a rebuilt ELF during verify")
    parser.add_argument("--registry",default="builtin",help="builtin, local catalog directory or HTTPS URL")
    parser.add_argument("--sha256",help="trusted digest for an exact package")
    parser.add_argument("--budget-bytes",type=int,help="reject a linked ELF larger than this byte limit")
    parser.add_argument("--budget-cu", type=int, help="reject if modeled local instructions plus external allowance exceed this limit")
    parser.add_argument("--external-cu", type=int, help="assumed total syscall and CPI cost, including retries")
    parser.add_argument("--no-opt", action="store_true", help="use the 0.5 code generator")
    parser.add_argument("-o", type=Path)
    parser.add_argument("--emit", choices=["so","rbb","asm","bits","json","idl","mjs","ts","rs"], default="so")
    args = parser.parse_args(sys.argv[2:] if cmd else sys.argv[1:])
    try:
        if args.profile:
            if cmd not in (None, "build", "check", "verify") or args.src.suffix in (".rbb", ".bits"):
                raise ValueError("--profile requires a source build, check or verify")
            # Prevent a named policy from silently changing with a manual flag.
            compatible = {"src", "profile", "emit", "o", "budget_bytes", "budget_cu",
                          "external_cu", "against", "cpi_spec", "registry"}
            for key, value in vars(args).items():
                if key in compatible:
                    continue
                if value != parser.get_default(key):
                    raise ValueError("--profile conflicts with --" + key.replace("_", "-"))
        if args.bounded_ratios and not args.path_bounds:
            raise ValueError("--bounded-ratios requires --path-bounds")
        if args.relational_bounds and (not args.optimize_checked or args.no_opt):
            raise ValueError("--relational-bounds requires --optimize-checked without --no-opt")
        if args.path_bounds and not (args.range_opt or args.optimize_checked):
            raise ValueError("--path-bounds requires --range-opt or --optimize-checked")
        if args.compact_ratios and not (args.range_opt or args.optimize_checked):
            raise ValueError("--compact-ratios requires --range-opt or --optimize-checked")
        if args.scalar_cleanup and not args.optimize_checked:
            raise ValueError("--scalar-cleanup requires --optimize-checked")
        if args.fixed_layout and not args.optimize_checked:
            raise ValueError("--fixed-layout requires --optimize-checked")
        if args.optimize_checked:
            if cmd not in (None, "build", "check"):
                raise ValueError("--optimize-checked requires compilation, build or check")
            if (args.no_opt or args.no_specialize or args.compact_errors or args.live_alloc
                    or args.fast_returns is not None or args.short_power is not None
                    or args.range_opt or args.fused or args.compact_wide or args.precision
                    or args.tuned or args.global_alloc or args.adaptive or args.pair_ratios):
                raise ValueError("--optimize-checked conflicts with other code generation policies")
        if args.cpi_spec and (cmd!="verify" or args.equivalence):raise ValueError("custom CPI specs require IR verify")
        if args.equivalence and (cmd!="verify" or args.no_opt):raise ValueError("--equivalence needs optimized verify")
        if args.against and cmd!="verify":raise ValueError("--against requires verify")
        p = args.src
        base=Path.cwd()
        if cmd=="packages":
            print(json.dumps(registry.index(args.registry),indent=2))
            return
        if cmd=="install":return registry.install(base,args.registry,str(p),args.sha256)
        if cmd=="new":return project.create(p)
        if cmd=="add":return project.change(base,source=p)
        if cmd=="remove":return project.change(base,remove=str(p))
        if cmd=="deps":
            print(json.dumps(project.lock(base),indent=2))
            return
        if cmd=="build" and args.o is None:
            args.o=project.local(base,'build/'+p.stem+'.'+args.emit)
            args.o.parent.mkdir(exist_ok=True)
        out = args.o or p.with_suffix("." + args.emit)
        if out.resolve() == p.resolve():
            raise ValueError("choose a different output")
        metadata={}
        if args.profile:
            from rb.build_profile import manifest, prepare
            blob, compiler = prepare(project.source(p), metadata, args.profile)
        elif p.suffix == ".rbb":
            blob = p.read_bytes()
        elif p.suffix == ".bits":
            blob = legacy.parse_bits(p.read_text())
        else:
            text = project.source(p)
            first = next(legacy.lines(text), (0, [""]))[1][0]
            blob = ir.encode(text,metadata,native_loops=args.native_loops) if first == "program" else legacy.assemble(text)
        if args.optimize_checked and not blob.startswith(ir.FAMILIES):
            raise ValueError("--optimize-checked requires checked integers")
        if args.profile:
            if args.cpi_spec:
                compiler.p.cpi_spec = json.loads(args.cpi_spec.read_text())
            elf, asm = compiler.build(verify_all=cmd == "verify")
        elif blob.startswith((MAGIC,*ir.FAMILIES)):
            compiler = Compiler(Program(blob), not args.no_opt)
            if args.optimize_checked:
                if not compiler.typed_integers:
                    raise ValueError("--optimize-checked requires checked integers")
                compiler.typed_ranges = compiler.compact_math = compiler.register_alloc = True
                compiler.scalar_cleanup = args.scalar_cleanup
                compiler.fixed_layout = args.fixed_layout
            compiler.compact_errors=args.compact_errors
            if args.fast_returns is not None:compiler.fast_returns=args.fast_returns
            if args.no_specialize:compiler.specialize=False
            compiler.path_bounds=args.path_bounds
            compiler.relational_bounds=args.relational_bounds
            compiler.bounded_ratios=args.bounded_ratios
            compiler.compact_ratios=args.compact_ratios
            compiler.range_opt=args.range_opt
            args.fused |= args.range_opt
            compiler.fused=args.fused
            args.compact_wide |= args.fused
            compiler.compact_wide=args.compact_wide
            args.precision |= args.compact_wide
            compiler.precision=args.precision
            args.tuned |= args.precision
            compiler.tuned=args.tuned
            args.global_alloc |= args.tuned
            compiler.global_alloc=args.global_alloc
            args.adaptive |= args.global_alloc
            compiler.adaptive=args.adaptive
            args.pair_ratios |= args.adaptive
            compiler.live_alloc=args.live_alloc or args.pair_ratios
            compiler.paired=args.pair_ratios
            if args.pair_ratios and (not compiler.compact_errors or not compiler.fast_returns or not compiler.specialize or args.no_opt):
                raise ValueError("--pair-ratios needs optimized compact errors, specialization and fast returns")
            if args.short_power is not None:compiler.short_power=args.short_power
            if args.cpi_spec:compiler.p.cpi_spec=json.loads(args.cpi_spec.read_text())
            elf, asm = compiler.build(verify_all=cmd=="verify")
        else:
            if args.emit in ("json","idl","mjs","ts","rs"):
                raise ValueError("this output requires a modern Rootbit program")
            elf = legacy.compile_program(blob)
            asm = "\n".join(legacy.listing(elf))
        if args.budget_bytes is not None and len(elf)>args.budget_bytes:
            raise ValueError(f"ELF size {len(elf)} exceeds budget of {args.budget_bytes} bytes")
        if args.external_cu is not None and args.budget_cu is None:
            raise ValueError("--external-cu requires --budget-cu")
        if args.budget_cu is not None:
            if not blob.startswith((MAGIC,*ir.FAMILIES)):
                raise ValueError("budget checks require a modern Rootbit program")
            total = enforce_budget(compiler,args.budget_cu,args.external_cu)
            print(f"Modeled CU {total}/{args.budget_cu} including {args.external_cu or 0} assumed external CU",file=sys.stderr)
        if cmd=="verify":
            if not blob.startswith(ir.FAMILIES) or not compiler.verification:
                raise ValueError("verify requires binary IR and verification properties")
            import hashlib
            report=dict(compiler.verification,ir_sha256=hashlib.sha256(blob).hexdigest(),
                        elf_sha256=hashlib.sha256(elf).hexdigest(),profile=analyze(compiler))
            if args.profile:
                report["build_manifest"] = manifest(blob, compiler, metadata, elf)
                report["scope"] = "IR properties"
            if args.against:
                if args.against.read_bytes()!=elf:raise ValueError("ELF differs from verified rebuild")
                report["identical_rebuild"]=True
            if args.equivalence:
                from rb.equiv import compare
                report["equivalence"]=compare(blob,compiler,elf)
            result=json.dumps(report,indent=2)+"\n"
            if args.o:
                if args.against and args.against.resolve()==args.o.resolve():
                    raise ValueError("cannot overwrite comparison ELF")
                args.o.write_text(result)
            else:print(result,end="")
            return
        if args.emit in ("idl","mjs","ts","rs"):
            abi = client.interface(compiler.p,metadata)
            result = (client.sdk(abi) if args.emit=="mjs" else client.typed(abi,args.emit=="rs") if args.emit in ("ts","rs") else json.dumps(abi,indent=2)+"\n").encode()
        elif args.emit=="json":
            report = analyze(compiler)
            if args.profile:
                report["build_manifest"] = manifest(blob, compiler, metadata, elf)
            result = (json.dumps(report,indent=2)+"\n").encode()
        else:
            result = {"so":elf,"rbb":blob,"asm":asm.encode(),
                      "bits":" ".join(format(b,"08b") for b in blob).encode()}[args.emit]
        if cmd=="check":
            print(f"{p} OK")
            return
        out.write_bytes(result)
        print(out, len(result), "bytes")
    except (OSError, ValueError, RecursionError, SyntaxError, IndexError, TypeError, AttributeError) as exc:
        if cmd=="verify":
            print(json.dumps(getattr(exc,"result",dict(status="inconclusive",reason=str(exc))),indent=2))
            raise SystemExit(1)
        parser.error(str(exc))

if __name__ == "__main__":
    main()
