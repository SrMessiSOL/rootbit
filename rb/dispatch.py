"""Link checked Rootbit handlers with a leading byte selector. No specializations."""

import ast
import struct
from .collections import AT
from .sbpf import Assembler, elf
from .compiler import Compiler
from .language import Program, check
from . import ir


def _error_map(errors, decode_first):
    # Only explicit application errors and named ABI checks may be mapped.
    # Solana encodes Custom(0) as 1<<32. Returning literal zero means success.
    errors = dict(errors or {})
    alias_pairs = set()
    for key, value in errors.items():
        check(isinstance(key, str), "expected error name")
        if key.startswith("alias."):
            parts = key.split(".")
            check(decode_first and len(parts) == 3 and all(parts[1:]),
                  "alias pairs require decode_first and two roles")
            alias_pairs.add(key)
        check(
            value in ("IllegalOwner", "InsufficientFunds", "InvalidAccountData",
                      "IncorrectProgramId", "InvalidArgument", "UninitializedAccount",
                      "InvalidInstructionData", "NotEnoughAccountKeys",
                      "MissingRequiredSignature", "AccountAlreadyInitialized", "ArithmeticOverflow",
                      "AccountNotRentExempt", "InvalidSeeds", "BorshIoError")
            or (type(value) is int and 0 <= value < 2**31),
            "expected custom error number",
        )
        check(
            key in {"alias", "callee", "instruction", "accounts", "extra_accounts"} or key in alias_pairs
            or key.startswith(("size.", "pda.", "seeds.", "owner.","signer.","mut.","target.","duplicate."))
            or (key.startswith("custom.") and key[7:].isdigit() and int(key[7:]) >= 16),
            "invalid named ABI check",
        )
        if value == "UninitializedAccount":
            errors[key] = 10 << 32
        elif value == "MissingRequiredSignature":errors[key]=8<<32
        elif value == "AccountAlreadyInitialized":errors[key]=9<<32
        elif value == "InvalidSeeds":errors[key]=14<<32
        elif value == "BorshIoError":errors[key]=15<<32
        elif value == "ArithmeticOverflow":errors[key]=24<<32
        elif value == "AccountNotRentExempt":errors[key]=16<<32
        elif value == "InvalidInstructionData":errors[key]=3<<32
        elif value == "NotEnoughAccountKeys":errors[key]=11<<32
        elif value == "IncorrectProgramId":errors[key]=7<<32
        elif value == "InvalidArgument":errors[key]=2<<32
        elif value == "InvalidAccountData":
            errors[key] = 4 << 32
        elif value == "InsufficientFunds":
            errors[key] = 6 << 32
        elif value == "IllegalOwner":
            errors[key] = 18 << 32
        elif value == 0:
            errors[key] = 1 << 32
    return errors, alias_pairs


def _counted(program, typed, policy):
    """Bind a wire count to a typed final byte array, never to arbitrary offsets."""
    check(isinstance(policy, tuple) and len(policy) == 4, "expected counted input policy")
    count, name, stride, minimum = policy
    check(typed and typed.analysis.entry and not typed.analysis.fallback
          and not program.functions and not program.pdas, "counted input requires a plain typed entry")
    check(isinstance(name, str) and isinstance(count, str)
          and type(stride) is int and stride > 0 and type(minimum) is int and minimum >= 0,
          "invalid counted input fields")
    fields = next(d.fields for d in typed.analysis.declarations if d.prefix[0] == "input")
    offset, kind = program.inputs.get(count, (-1, None))
    first = name + "__rbi_span__0"
    header = program.inputs.get(first, (-1, None))[0]
    capacity = program.input_size - header
    check((count, "u8") in fields and kind == "u8" and 0 < offset < header
          and fields[-1] == (name, f"u8[{capacity}]")
          and 0 < capacity <= 1024 and capacity % stride == 0
          and minimum <= capacity // stride <= 255,
          "expected a prefix u8 count and a final byte array of complete records")
    suffix = {k for k, (pos, _) in program.inputs.items() if pos >= header}
    check(all(program.inputs.get(name + "__rbi_span__" + str(i)) == (header + i, "u8")
              for i in range(capacity)), "invalid counted input span")
    # All variable-byte references must go through the physical index
    # operation, even when the source subscript is a constant.
    for _, row in program.body:
        for term in row:
            if not isinstance(term, ast.expr):
                check(term not in suffix, "unexpected counted input reference")
                continue
            indexed = {n.args[0] for n in ast.walk(term) if isinstance(n, ast.Call)
                       and isinstance(n.func, ast.Name) and n.func.id == AT and len(n.args) == 3
                       and isinstance(n.args[0], ast.Name) and n.args[0].id == first}
            check(all(n.id not in suffix or n in indexed for n in ast.walk(term)
                      if isinstance(n, ast.Name)), "unbounded counted input read")
    return offset, header, stride, minimum


def bundle(routes, *, errors=None, share=True, allow_trailing_input=False, outline=False, repeats=False,
           decode_first=False, allow_extra_accounts=False, wire_variants=False, counted_inputs=None,
           long_dispatch=False, handler_errors=None, compact_math=False, match_by_content=False,
           compact_scan=False, compact_predicates=False, signed_word=False, reuse_literals=False,
           register_alloc=False, typed_ranges=False, trailing_inputs=None, record_bounds=False,
           nested=False, store_bounds=False, byte_stores=False, owner_before_size=False, word_proofs=False,
           header_guards=None, dispatch_order=None, prefix_loops=False, packed_loads=False,
           wide_ratio=False, tail_zero=False, group_fallback=False, runtime_cpi_writes=None,
           private_spills=False, field_ranges=False, inline_bump=False, compact_cpi=False,
           writable_after_guards=False, compact_ratios=False, path_bounds=False,
           bounded_ratios=False, group_input_strides=None, group_wire_bounds=False, scalar_cleanup=False,
           skip_quotient_zeros=False, word_quotients=False, compact_words=False,
           frame_registers=False, source_reuse=False, frame_values=False, fused_borrow=False,
           shift_pairs=False, flow_values=False, operand_reuse=False, arity_fallthrough=False,
           shared_width=False, reuse_arity=False, wire_seeds=False, cpi_slots=False,
           _trace=None, _layout=None, _interfaces=None):
    check(type(wire_seeds) is bool and type(cpi_slots) is bool, "expected explicit seed and CPI policy")
    check(type(inline_bump) is bool, "expected explicit bump policy")
    check(type(compact_cpi) is bool, "expected CPI compaction policy")
    check(type(writable_after_guards) is bool and (not writable_after_guards or
          (decode_first and not allow_extra_accounts and not header_guards and not runtime_cpi_writes)),
          "writable constraints require ordinary decode-first roles")
    check(type(field_ranges) is bool and (not field_ranges or typed_ranges),
          "field ranges require typed ranges")
    check(type(private_spills) is bool and (not private_spills or register_alloc and typed_ranges and not outline),
          "private spills require registers and typed ranges without outlining")
    check(type(group_fallback) is bool, "expected explicit group fallback policy")
    # Calls trade execution cost for deployment size. Preserve earlier ELF by default.
    check(type(outline) is bool and (not outline or share), "outlining requires shared code")
    check(type(repeats) is bool and (not repeats or outline), "repeated regions require outlining")
    check(type(compact_math) is bool, "expected explicit compact arithmetic policy")
    check(type(compact_scan) is bool and (not compact_scan or decode_first),
          "compact scan requires decode_first")
    check(type(register_alloc) is bool, "expected explicit register policy")
    check(type(typed_ranges) is bool, "expected explicit typed range policy")
    check(type(skip_quotient_zeros) is bool and (not skip_quotient_zeros or typed_ranges),
          "skipping quotient zeros requires typed ranges")
    check(type(word_quotients) is bool and (not word_quotients or typed_ranges),
          "word quotients require typed ranges")
    check(type(fused_borrow) is bool and (not fused_borrow or word_quotients),
          "fused borrow requires word quotients")
    check(type(compact_words) is bool and (not compact_words or register_alloc and typed_ranges and not outline),
          "compact words require registers and typed ranges without outlining")
    check(type(frame_registers) is bool and (not frame_registers or register_alloc and typed_ranges and not outline),
          "frame registers require registers and typed ranges without outlining")
    check(type(source_reuse) is bool and (not source_reuse or frame_registers),
          "source reuse requires frame registers")
    check(type(frame_values) is bool and (not frame_values or source_reuse),
          "frame values require source reuse")
    check(type(shift_pairs) is bool and (not shift_pairs or frame_values),
          "shift pairs require frame values")
    check(type(flow_values) is bool and (not flow_values or frame_values),
          "flow values require frame values")
    check(type(operand_reuse) is bool and (not operand_reuse or flow_values),
          "operand reuse requires flow values")
    check(type(arity_fallthrough) is bool and (not arity_fallthrough or compact_scan and operand_reuse),
          "arity fallthrough requires compact scan and operand reuse")
    check(type(shared_width) is bool and (not shared_width or decode_first and typed_ranges),
          "shared width requires typed decode-first dispatch")
    check(type(reuse_arity) is bool and (not reuse_arity or decode_first and typed_ranges),
          "arity reuse requires typed decode-first dispatch")
    check(type(scalar_cleanup) is bool and (not scalar_cleanup or register_alloc and typed_ranges and not outline),
          "scalar cleanup requires registers and typed ranges without outlining")
    check(type(word_proofs) is bool and (not word_proofs or typed_ranges),
          "word proofs require typed ranges")
    check(type(prefix_loops) is bool and (not prefix_loops or typed_ranges),
          "prefix loops require typed ranges")
    check(type(packed_loads) is bool and (not packed_loads or typed_ranges),
          "packed loads require typed ranges")
    check(type(path_bounds) is bool and (not path_bounds or typed_ranges),
          "path bounds require typed ranges")
    check(type(bounded_ratios) is bool and (not bounded_ratios or path_bounds),
          "bounded ratios require path bounds")
    check(type(compact_ratios) is bool and (not compact_ratios or typed_ranges),
          "compact ratios require typed ranges")
    check(type(wide_ratio) is bool and (not wide_ratio or typed_ranges),
          "wide ratio requires typed ranges")
    check(type(tail_zero) is bool and (not tail_zero or typed_ranges),
          "tail zero requires typed ranges")
    check(type(compact_predicates) is bool, "expected explicit predicate policy")
    check(type(signed_word) is bool, "expected explicit signed word policy")
    check(type(reuse_literals) is bool and (not reuse_literals or register_alloc and typed_ranges),
          "literal reuse requires registers and typed ranges")
    check(type(nested) is bool and (not nested or outline and typed_ranges),
          "nested regions require outlining and typed ranges")
    check(type(record_bounds) is bool and (not record_bounds or typed_ranges),
          "record bounds require typed ranges")
    check(type(byte_stores) is bool and (not byte_stores or typed_ranges),
          "byte stores require typed ranges")
    check(type(store_bounds) is bool and (not store_bounds or typed_ranges),
          "store bounds require typed ranges")
    check(type(match_by_content) is bool and (not match_by_content or outline),
          "content matching requires outlining")
    check(type(allow_trailing_input) is bool, "expected explicit trailing input policy")
    check(type(decode_first) is bool and type(allow_extra_accounts) is bool
          and (decode_first or not allow_extra_accounts), "extra accounts require decode_first")
    check(type(owner_before_size) is bool and (not owner_before_size or decode_first),
          "owner_before_size requires decode_first")
    check(header_guards is None or isinstance(header_guards, dict), "expected header guard map")
    header_guards = dict(header_guards or {})
    check(not header_guards or (owner_before_size and compact_predicates and not allow_extra_accounts
          and not wire_variants and not allow_trailing_input), "header guards require exact owner-first dispatch")
    check(type(wire_variants) is bool and
          (not wire_variants or (decode_first and not allow_trailing_input)),
          "wire variants require decode_first with exact input sizes")
    check(type(long_dispatch) is bool, "expected explicit long dispatch policy")
    counted_inputs = dict(counted_inputs or {})
    check(not counted_inputs or wire_variants, "counted input requires exact wire variants")
    check(trailing_inputs is None or isinstance(trailing_inputs, (set, frozenset)),
          "expected a set of trailing input sources")
    trailing_inputs = frozenset(trailing_inputs or ())
    check(not trailing_inputs or (decode_first and not allow_trailing_input and not wire_variants),
          "per-handler trailing inputs require decode_first without wire variants or global trailing input")
    errors, alias_pairs = _error_map(errors, decode_first)
    split_arity = "extra_accounts" in errors
    check(not split_arity or (decode_first and not allow_extra_accounts),
          "extra_accounts errors require exact decode_first")
    local_errors = {}
    for source, overrides in dict(handler_errors or {}).items():
        mapping, _ = _error_map(overrides, decode_first)
        check(all(k.startswith(("custom.", "mut.", "signer.", "alias.")) for k in mapping),
              "expected handler custom, permission or alias error")
        local_errors[source] = mapping
    a = Assembler()
    unused_pairs = alias_pairs.copy()
    unused_targets = {key for key in errors if key.startswith("target.")}
    groups = {}
    seen = set()
    choices={}
    for tag, source in routes:
        if isinstance(tag,tuple):
            tag,sub=tag
            check(type(sub)==int and 0<=sub<=255,"invalid variant")
            choices[tag,source]=sub
        check(
            type(tag) is int and 0 <= tag < 256 and (tag, source) not in seen,
            "duplicate or invalid selector",
        )
        seen.add((tag, source))
        groups.setdefault(tag, []).append(source)
    check(groups, "empty dispatch")
    # Reorder only the selector tests. Variant resolution, body placement
    # and shared code must continue to use the original route list.
    if dispatch_order is None:
        tags = sorted(groups)
    else:
        check(decode_first and type(dispatch_order) in (tuple, list),
              "dispatch_order requires decode_first and a tuple or list")
        tags = tuple(dispatch_order)
        check(len(tags) == len(groups) and all(type(tag) is int for tag in tags)
              and set(tags) == groups.keys(), "dispatch_order must list each selector exactly once")
    bodies = {}
    checked = {}
    tails = {}
    offsets = {}
    counts = set()
    repeated = False
    arity = {}
    lookup_caps = {}
    widths = {}
    if decode_first:
        check(not choices, "decode_first requires one-byte selectors")
    layouts={}
    sources = dict.fromkeys(s for items in groups.values() for s in items)
    from . import borsh
    lowered = {s: borsh.lower(s) for s in sources}
    schemas = {s: spec for s, (_, spec) in lowered.items() if spec}
    if schemas:
        check(decode_first and not (allow_trailing_input or allow_extra_accounts or outline
              or wire_variants or counted_inputs or header_guards or trailing_inputs
              or group_input_strides or _trace is not None)
              and all(len(v) == 1 or schemas.keys().isdisjoint(v) for v in groups.values()),
              "Borsh requires an unambiguous checked decode-first route")
        trailing_inputs = frozenset(schemas)
    check(runtime_cpi_writes is None or type(runtime_cpi_writes) is dict,
          "expected per-handler CPI write policy")
    runtime_cpi_writes = dict(runtime_cpi_writes or {})
    check(not runtime_cpi_writes or (decode_first and not allow_extra_accounts
          and runtime_cpi_writes.keys() <= sources.keys()),
          "CPI write policy requires known decode-first handlers")
    check(header_guards.keys() <= sources.keys() and header_guards.keys().isdisjoint(trailing_inputs)
          and all(len(v) == 1 or header_guards.keys().isdisjoint(v) for v in groups.values()),
          "header guards require a unique exact route")
    check(local_errors.keys() <= sources.keys(), "unknown handler error source")
    check(counted_inputs.keys() <= sources.keys(), "unknown counted input source")
    check(trailing_inputs <= sources.keys(), "unknown trailing input source")
    # A trailing record is mandatory for each additional owned account.
    # Only explicitly suffixed sources can permit bytes beyond this span.
    check(group_input_strides is None or isinstance(group_input_strides, dict),
          "expected a group input stride map")
    group_input_strides = dict(group_input_strides or {})
    check(type(group_wire_bounds) is bool and (not group_wire_bounds or
          (group_input_strides and typed_ranges and not outline)),
          "group wire bounds require explicit strides, typed ranges and no outlining")
    check(group_input_strides.keys() <= trailing_inputs and
          all(type(step) is int and 0 < step < 2**31 for step in group_input_strides.values()),
          "group input strides require a known trailing source and a positive immediate")
    check(all(len(variants) == 1 or trailing_inputs.isdisjoint(variants)
              or (not allow_extra_accounts and trailing_inputs.issuperset(variants))
              for variants in groups.values()), "ambiguous trailing input selector")
    for source in sources:
        metadata = {} if _interfaces is not None else None
        blob, typed = ir.encode_typed(lowered[source][0], metadata=metadata, compact_predicates=compact_predicates,
                                      signed_word=signed_word, byte_stores=byte_stores,
                                      skip_quotient_zeros=skip_quotient_zeros, word_quotients=word_quotients,
                                      fused_borrow=fused_borrow)
        # Preserve the automatic frame-pressure fallback independently
        # of the signed representation requested by the caller.
        if (not compact_predicates and outline and typed and typed.analysis.entry
                and len(typed.analysis.entry.statements) <= 4096 // 8
                and sum(1 for row in ir.decode(blob) if row and row[0] in ("let", "var")) > 4096 // 8):
            metadata = {} if _interfaces is not None else None
            blob, typed = ir.encode_typed(lowered[source][0], metadata=metadata, compact_predicates=True, signed_word=signed_word,
                                          byte_stores=byte_stores, skip_quotient_zeros=skip_quotient_zeros,
                                          word_quotients=word_quotients, fused_borrow=fused_borrow)
        p = Program(blob)
        spec = schemas.get(source)
        if spec:
            borsh.validate(p, spec)
        if _interfaces is not None:
            from .client import interface
            abi = interface(p, metadata)
            if spec:
                abi.update(format="rootbit-borsh-1", borsh=spec,
                           fixedInstructionBytes=abi.pop("instructionBytes"))
            _interfaces[source] = blob, abi
        if unused_targets:
            seen_targets = set()
            for role in p.accounts.values():
                if role.pinned:
                    unused_targets.discard("target." + role.name)
                if role.target is not None and role.target not in seen_targets:
                    unused_targets.discard("target." + role.name)
                    seen_targets.add(role.target)
        check(
            p.input_size > 0 and next(iter(p.inputs.values()))[1] == "u8",
            "expected leading u8 selector",
        )
        if source in group_input_strides:
            check(p.remaining and p.remaining[2] == "owned_group",
                  "group input strides require a bounded owned group")
        if p.remaining and p.remaining[2] in ("lookup", "owned_group"):
            check(decode_first and not allow_extra_accounts and not choices
                  and all(len(v) == 1 or (group_fallback and source in trailing_inputs
                                           and p.remaining[2] == "owned_group")
                          for v in groups.values() if source in v),
                  "lookup requires unambiguous decode_first dispatch")
            lookup_caps[source] = p.remaining[1]
        if decode_first:
            check(not p.remaining or source in lookup_caps, "decode_first requires fixed declared accounts")
            widths[source] = p.input_size
        compiler = Compiler(p) if _trace is None else _trace.compiler(source, blob, typed, p)
        if source in runtime_cpi_writes:
            from .cpi_writes import validate
            compiler.runtime_cpi_writes = validate(p, typed, runtime_cpi_writes[source])
        compiler.dispatch_tail = allow_extra_accounts
        # select_accounts compares r2 to the exact count before jumping.
        # Keep the full prologue for varying layouts and indirect calls.
        if (reuse_arity and not (allow_extra_accounts or p.remaining or long_dispatch
                                 or outline or wire_variants or header_guards
                                 or allow_trailing_input or trailing_inputs)):
            compiler._entry_arity = len(p.accounts)
        compiler.owner_before_size = owner_before_size
        if source in header_guards:
            from .header_guards import prepare
            compiler.header_rules, compiler.header_rows = prepare(p, typed, header_guards[source])
        compiler.outlining = outline
        compiler.compact_math = compact_math
        compiler.register_alloc = register_alloc
        compiler.scalar_cleanup = scalar_cleanup and compiler.typed_integers
        compiler.compact_words = compact_words
        compiler.frame_registers = frame_registers
        compiler.source_reuse = source_reuse
        compiler.frame_values = frame_values
        compiler.shift_pairs = shift_pairs
        compiler.flow_values = flow_values
        compiler.operand_reuse = operand_reuse
        compiler.private_spills = private_spills
        compiler.field_ranges = field_ranges
        compiler.typed_ranges = typed_ranges
        compiler.word_proofs = word_proofs
        compiler.prefix_loops = prefix_loops
        compiler.packed_loads = packed_loads
        compiler.inline_bump = inline_bump
        compiler.compact_cpi = compact_cpi
        compiler.wire_seeds = wire_seeds
        compiler.cpi_slots = cpi_slots
        if writable_after_guards:
            from .header_guards import writable_boundary
            compiler.writable_guard = writable_boundary(p, typed)
        compiler.wide_ratio = wide_ratio
        compiler.compact_ratios = compact_ratios
        compiler.path_bounds = path_bounds
        compiler.bounded_ratios = bounded_ratios
        compiler.tail_zero = tail_zero
        if group_wire_bounds:
            compiler.wire_stride = group_input_strides.get(source)
        compiler.reuse_literals = reuse_literals
        compiler.record_bounds = record_bounds
        compiler.store_bounds = store_bounds
        compiler.byte_stores = byte_stores
        if source in counted_inputs:
            compiler.counted_input = _counted(p, typed, counted_inputs[source])
            _, header, stride, minimum = compiler.counted_input
            widths[source] = range(header + minimum * stride, p.input_size + 1, stride)
        overrides = local_errors.get(source, {})
        for key in overrides:
            if key.startswith(("mut.", "signer.")):
                flag, name = key.split(".", 1)
                role = p.accounts.get(name)
                check(role and not role.alias and flag in role.flags
                      and not (flag == "mut" and "runtime_data" in role.flags),
                      "unknown or unchecked handler permission")
                check(flag != "mut" or name not in compiler.runtime_cpi_writes,
                      "conflicting handler permission and CPI write policy")
        compiler.abi_errors = {**errors, **overrides}
        local_pairs = {k for k in overrides if k.startswith("alias.")}
        if alias_pairs or local_pairs:
            compiler.unused_alias_pairs = unused_pairs | local_pairs
        compiler.allow_trailing_input = allow_trailing_input or source in trailing_inputs
        compiler.borsh = spec
        check(compiler.typed_integers, "expected checked handler")
        binary = compiler.build()[0]
        if compiler.unused_alias_pairs is not None:
            check(not local_pairs & compiler.unused_alias_pairs, "unused handler alias pair")
            unused_pairs.intersection_update(compiler.unused_alias_pairs)
        code = binary[120:]
        check(elf(code) == binary and len(code) % 8 == 0, "unexpected handler ELF layout")
        starts = [pc for name, pc in compiler.sections
                  if name.startswith("native ") or name == "shared wide arithmetic"]
        if share and starts:
            first = min(starts)
            check(code[first * 8 - 8] == 0x95, "native section requires an explicit exit")
            tails[source] = code[first * 8 :]
            code = code[: first * 8]
        if outline and typed and typed.analysis.entry and not starts:
            checked[source] = compiler
        bodies[source] = code
        arity[source] = len(p.accounts)
        if any(s==source for _,s in choices):
            check(len(p.inputs)>=2 and list(p.inputs.values())[1]==(1,"u8"),"variant requires second byte")
            check(len(p.accounts)<=30,"variant mask too wide")
            mask=sum(1<<i for i,a in enumerate(p.accounts.values()) if a.alias)
            layouts[source]=(mask,range(len(p.accounts),len(p.accounts)+(p.remaining[1] if p.remaining else 0)+1,len(p.group) or 1))
        if p.remaining:
            check(source in layouts or source in lookup_caps or all(len(v) == 1 for v in groups.values()), "ambiguous variadic routes")
            counts.update(range(len(p.accounts), len(p.accounts) + p.remaining[1] + 1))
        else:
            counts.add(len(p.accounts))
        repeated |= any(a.alias or "token_interface" in a.flags for a in p.accounts.values())
        targets = [acc.target for acc in p.accounts.values() if acc.target is not None]
        repeated |= len(targets) != len(set(targets))
    check(not unused_pairs, "unknown or unused alias pair")
    check(not unused_targets, "unknown or unused static target")
    if choices:a.const(5,0)
    a.mov(3, 1)
    a.load(2, 3)
    if decode_first:
        # r1 remains the ABI pointer, r2 is arity, r3 points at the data length.
        # A duplicate occupies one word. Handlers recheck all declared roles.
        a.branch(">", 2, 255, "arity")
        a.alu("+", 3, 8)
        a.mov(5, 2)
        if not compact_scan:
            a.mark("scan")
        a.branch("==", 5, 0, "data")
        if compact_scan:
            a.mark("scan")
        a.load(4, 3, 0, 1)
        if compact_scan:
            # Full records fall through after advancing. A short record
            # must never be read at +80, even if it is the last account.
            a.branch("==", 4, 255, "full")
            a.alu("+", 3, 8)
            a.jump("next")
            a.mark("full")
        else:
            a.branch("!=", 4, 255, "dup")
        a.load(4, 3, 80)
        a.alu("+", 4, 10343)
        a.alu("&", 4, -8)
        a.alu("+", 3, 4, reg=True)
        if not compact_scan:
            a.jump("next")
            a.mark("dup")
            a.alu("+", 3, 8)
        a.mark("next")
        a.alu("-", 5, 1)
        a.repeat_bounds[len(a.insns)] = 255
        if compact_scan:
            a.branch("!=", 5, 0, "scan")
        else:
            a.jump("scan")
    else:
        start = a.label()
        for count in sorted(counts):
            a.branch("==", 2, count, start)
        a.finish(1)
        a.mark(start)
        a.alu("+", 3, 8)
        # Walk distinct account records without consuming r1, the handler's ABI pointer.
        for i in range(max(counts)):
            if i in counts:
                a.branch("==", 2, i, "data")
            a.load(4, 3, 0, 1)
            if repeated:
                full, done = a.label(), a.label()
                a.branch("==", 4, 255, full)
                if choices and i<30:a.alu("|",5,1<<i)
                a.alu("+", 3, 8)
                a.jump(done)
                a.mark(full)
            else:
                a.branch("!=", 4, 255, "alias")
            a.load(4, 3, 80)
            a.alu("+", 4, 10343)
            a.alu("&", 4, -8)
            a.alu("+", 3, 4, reg=True)
            if repeated:
                a.mark(done)
    a.mark("data")
    # Decode-first forbids mask choices. At this point the scan is done
    # and r5 is free until the selected handler takes control. All width
    # tests use the exact length already checked for empty input.
    # At each decode-first handler entry r3 is the length address and
    # r5 is its value. The owner-before-size failure path uses both.
    # If keep_width is false, selector matches below reload r5 from r3.
    keep_width = decode_first and typed_ranges
    width_reg = 5 if keep_width else 4
    a.load(width_reg, 3)
    # Every checked handler begins with a u8. If the complete length set
    # is a single positive constant, equality implies a safe selector load.
    # Unknown selectors and wrong lengths already share the same rejection.
    # Header checks and extensible layouts can have different error priority.
    common_width = (shared_width and not (header_guards or allow_trailing_input
                    or trailing_inputs or counted_inputs or wire_variants or lookup_caps)
                    and len(set(widths.values())) == 1)
    if common_width:
        a.branch("!=", width_reg, next(iter(widths.values())), "bad")
    else:
        a.branch("==", width_reg, 0, "bad")
    a.load(4, 3, 8, 1)
    labels = {s: a.label() for s in bodies}

    def check_group_span(handler):
        if handler in group_input_strides:
            # After matching the selector and both arity bounds r4 is dead.
            # The group count is at most 255, so the product fits a u64.
            # Preserve the account count, input pointer and original length.
            a.mov(4, 2)
            a.alu("-", 4, arity[handler])
            a.alu("*", 4, group_input_strides[handler])
            a.alu("+", 4, widths[handler])
            a.branch("<", 5, 4, "bad", reg=True)

    def reject_arity():
        a.mark("arity")
        a.finish(errors.get("accounts", 1))

    def select_accounts(candidates, *, fallthrough=False):
        check(len({arity[s] for s in candidates}) == len(candidates),
              "ambiguous selector and arity")
        if len(candidates) == 1 and candidates[0] in lookup_caps:
            handler = candidates[0]
            a.branch("<", 2, arity[handler], "arity")
            a.branch(">", 2, arity[handler]+lookup_caps[handler], "excess" if split_arity else "arity")
            check_group_span(handler)
            a.jump(labels[handler])
            return
        if split_arity:
            # A gap between two legal arities is still missing accounts
            # for the next layout. Excess begins strictly above the largest.
            a.branch(">", 2, max(arity[s] for s in candidates), "excess")
        if len(candidates) == 1:
            handler = candidates[0]
            if fallthrough:
                # Only a matched selector and width can reach this test. Keep
                # the selector miss label after the arity exit, next to bad.
                a.branch(">=" if allow_extra_accounts else "==", 2, arity[handler], labels[handler])
                reject_arity()
            else:
                a.branch("<" if allow_extra_accounts else "!=", 2, arity[handler], "arity")
                a.jump(labels[handler])
        else:
            # Select once. Never retry a shorter layout on validation failure.
            for s in sorted(candidates, key=arity.get, reverse=True):
                a.branch(">=" if allow_extra_accounts else "==", 2, arity[s], labels[s])
            a.jump("arity")

    for tag in tags:
        variants = groups[tag]
        if decode_first:
            if len(variants) > 1 and variants[0] in trailing_inputs:
                # All alternatives opt into suffixes. Only the exact account
                # count can identify the minimum size. Never retry a shorter
                # prefix after a decode failure.
                bounded = [s for s in variants if s in lookup_caps]
                fixed = [s for s in variants if s not in lookup_caps]
                check(len({arity[s] for s in fixed}) == len(fixed) and len(bounded) <= 1,
                      "ambiguous selector and arity")
                if bounded:
                    tail, = bounded
                    low = arity[tail]
                    check(sorted(arity[s] for s in fixed) == list(range(low, low+len(fixed)))
                          and len(fixed) <= lookup_caps[tail], "ambiguous group fallback")
                skip = a.label()
                a.branch("!=", 4, tag, skip)
                if not keep_width:
                    a.load(5, 3)
                for s in sorted(fixed, key=arity.get):
                    following = a.label()
                    a.branch("!=", 2, arity[s], following)
                    a.branch("<", 5, widths[s], "bad")
                    a.jump(labels[s])
                    a.mark(following)
                if bounded:
                    a.branch("<", 2, low, "arity")
                    a.branch(">", 2, low + lookup_caps[tail], "excess" if split_arity else "arity")
                    if tail in group_input_strides:
                        check_group_span(tail)
                    else:
                        a.branch("<", 5, widths[tail], "bad")
                    a.jump(labels[tail])
                elif split_arity:
                    a.branch(">", 2, max(arity[s] for s in variants), "excess")
                a.jump("arity")
                a.mark(skip)
                continue
            layouts_by_size = {}
            for s in variants:
                for size in (widths[s] if s in counted_inputs else (widths[s],)):
                    layouts_by_size.setdefault(size, []).append(s)
            check(wire_variants or len(layouts_by_size) == 1, "ambiguous selector wire size")
            skip = a.label()
            a.branch("!=", 4, tag, skip)
            if not keep_width:
                a.load(5, 3)
            sizes = sorted(layouts_by_size)
            for width in sizes[:-1]:
                following = a.label()
                a.branch("!=", 5, width, following)
                select_accounts(layouts_by_size[width])
                a.mark(following)
            extensible = allow_trailing_input or variants[0] in trailing_inputs
            if variants[0] in schemas:
                borsh.emit(a, sizes[-1], schemas[variants[0]], "bad_borsh")
            elif not common_width and variants[0] not in header_guards:
                a.branch("<" if extensible else "!=", 5, sizes[-1], "bad")
            last_fixed = (arity_fallthrough and tag == tags[-1] and len(variants) == 1
                          and variants[0] not in counted_inputs and variants[0] not in lookup_caps)
            select_accounts(layouts_by_size[sizes[-1]], fallthrough=last_fixed)
            a.mark(skip)
        elif any((tag,s) in choices for s in variants):
            skip=a.label()
            a.branch("!=",4,tag,skip)
            a.load(4,3)
            a.branch("<",4,2,"bad")
            a.load(4,3,9,1)
            occupied=set()
            for s in variants:
                check((tag,s) in choices,"missing byte selector")
                sub=choices[tag,s]
                mask,sizes=layouts[s]
                nxt=a.label()
                a.branch("!=",4,sub,nxt)
                a.branch("!=",5,mask,nxt)
                for count in sizes:
                    key=(sub,mask,count)
                    check(key not in occupied,"ambiguous group layout")
                    occupied.add(key)
                    a.branch("==",2,count,labels[s])
                a.mark(nxt)
            a.jump("bad")
            a.mark(skip)
        elif len(variants) == 1:
            a.branch("==", 4, tag, labels[variants[0]])
        else:
            check(
                len(set(arity[s] for s in variants)) == len(variants),
                "ambiguous selector and arity",
            )
            skip = a.label()
            a.branch("!=", 4, tag, skip)
            for s in variants:
                a.branch("==", 2, arity[s], labels[s])
            a.jump("bad")
            a.mark(skip)
    a.mark("bad")
    a.finish(errors.get("instruction", 8))
    if schemas:
        a.mark("bad_borsh")
        a.finish(102)
    if decode_first:
        if "arity" not in a.labels:
            reject_arity()
        if split_arity:
            a.mark("excess")
            a.finish(errors["extra_accounts"])
    if not compact_scan:
        # Decode-first delegates all alias errors to the selected handler.
        a.mark("alias")
        a.finish(errors.get("alias", 2))
    from .outline import share_regions
    retained = {} if _trace is not None else None
    shared = share_regions(checked, bodies, retained=retained, repeats=repeats, nested=nested,
                           match_by_content=match_by_content,
                           entries=None if _trace is None else _trace.outlined)
    pc = len(a.insns)
    if long_dispatch:
        pc += 2 * len(bodies)
    starts_by_source = {}
    for s, code in bodies.items():
        starts_by_source[s] = pc
        if long_dispatch:
            a.mark(labels[s])
            distance = pc - len(a.insns) - 1
            check(0 < distance < 1 << 31, "dispatch call out of range")
            a.emit(0x85, src=1, imm=distance, text="call checked handler")
            a.emit(0x95, text="return handler status")
        else:
            a.labels[labels[s]] = pc
        if _trace is not None:
            _trace.place(s, pc, len(code) // 8, retained.get(s))
        pc += len(code) // 8
    pc += len(shared) // 8
    # Intern whole native sections only. Internal calls stay relative.
    for tail in dict.fromkeys(tails.values()):
        offsets[tail] = pc
        pc += len(tail) // 8
    if _trace is not None:
        for s, tail in tails.items():
            _trace.native[s] = offsets[tail]
    for s, tail in tails.items():
        code = bytearray(bodies[s])
        delta = offsets[tail] - starts_by_source[s] - len(code) // 8
        for i in range(0, len(code), 8):
            if code[i : i + 2] == bytes([0x85, 0x10]):
                rel = struct.unpack_from("<i", code, i + 4)[0]
                target = i + 8 + rel * 8
                check(len(code) <= target < len(code) + len(tail), "invalid native call")
                check(-(1 << 31) <= rel + delta < (1 << 31), "native call out of range")
                struct.pack_into("<i", code, i + 4, rel + delta)
        bodies[s] = bytes(code)
    # Dispatcher branches must reach a body or its local stub with a signed i16.
    # Internal branches move with the handler. Calls to separate tails use i32.
    for site, (_, _, _, target, _, _) in enumerate(a.insns):
        if isinstance(target, str):
            delta = a.labels[target] - site - 1
            check(-32768 <= delta <= 32767, "dispatch branch exceeds signed 16-bit reach")
    if _layout is not None:
        pos = len(a.insns)
        _layout.append(("dispatch", 0, pos))
        for i, code in enumerate(bodies.values(), 1):
            end = pos + len(code) // 8
            _layout.append((f"handler {i}", pos, end))
            pos = end
        _layout.append(("shared", pos, pos + len(shared) // 8))
        _layout.append(("native", pos + len(shared) // 8, pc))
    return elf(a.encode_linked()[0] + b"".join(bodies.values()) + shared + b"".join(offsets))
