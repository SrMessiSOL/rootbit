"""Check dynamic write frames in an exact, linked sBPF image."""

from bisect import bisect_right
from hashlib import sha256
import re
from rb.dispatch import bundle
from .check_keys import inspect_keys
from .check_lookup import inspect_lookups
from .check_numeric import inspect_numeric
from .check_reads import ReadCompiler, inspect_reads
from .check_writes import TracedCompiler, check_close_binding, decode, entrances, inspect_sites, require, target


class _Layout:
    def __init__(self, reads=False, fixed_regions=False, fixed_records=False):
        self.reads = reads
        self.fixed_records = fixed_records
        self.fixed_regions = fixed_regions
        self.handlers = {}
        self.layout = {}
        self.outlined = []
        self.native = {}

    def compiler(self, source, blob, typed, program):
        require(source not in self.handlers, "repeated dispatch compilation")
        reads = self.reads
        if self.fixed_records and not reads:
            from .check_records import needs_fixed_reads
            reads = needs_fixed_reads(source)
        compiler = ReadCompiler(program) if reads else TracedCompiler(program)
        compiler.fixed_regions = self.fixed_regions
        compiler.ranges = []
        expected = [(i, site) for i, (_, words) in enumerate(program.body)
                    if (site := target(words, self.fixed_regions)) is not None]
        self.handlers[source] = (compiler, expected, blob, typed)
        return compiler

    def place(self, source, start, size, retained):
        require(source not in self.layout, "repeated dispatch placement")
        self.layout[source] = dict(start=start, size=size, retained=retained)


def check_flow(trace, code, incoming):
    """Separate dispatch, each handler, outlined functions and native frames.

    Use procedure boundaries recorded before encoding any call displacement.
    Wide arithmetic shares internal error blocks, so its local jumps stay
    inside one region but only declared entries may be called.
    """
    handlers = set()
    functions = set()
    boundaries = {0}
    last = 0
    for source, placement in trace.layout.items():
        start = placement["start"]
        last = start + placement["size"]
        handlers.add(start)
        compiler = trace.handlers[source][0]
        sections = [pc for name, pc in compiler.sections
                    if name.startswith("native ") or name == "shared wide arithmetic"]
        if sections:
            first = min(sections)
            delta = trace.native.get(source, start + first) - first
            boundaries.update(pc + delta for pc in sections)
            functions.update(pc + delta for pc in sections)
            functions.update(compiler.labels[name] + delta for name in ("power", "ratio", "scaled")
                             if name in compiler.labels)
    shared = {last + pc for pc in trace.outlined}
    functions.update(shared)
    regions = sorted(boundaries | handlers | shared)
    for stop in regions[1:] + [len(code)]:
        require(0 < stop <= len(code) and code[stop-1][0] in (0x05, 0x95),
                f"fallthrough across linked boundary at PC {stop}")
    calls = []
    for dest, origins in incoming.items():
        target_region = bisect_right(regions, dest)
        for origin in origins:
            source_region = bisect_right(regions, origin)
            if code[origin][0] == 0x85:
                require((source_region == 1 and dest in handlers)
                        or (source_region != 1 and dest in functions and dest > origin),
                        f"call outside linked entry at PC {origin} to {dest}")
                calls.append((origin, dest))
            else:
                require(source_region == target_region or source_region == 1 and dest in handlers,
                        f"jump across linked boundary at PC {origin}")
    return dict(handler_entries=sorted(handlers), function_entries=sorted(functions),
                shared_entries=sorted(shared), calls=sorted(calls))


def check_bundle(routes, image, *, records=False, reads=False, numeric=False, fixed_regions=False,
                 direct_fields=False, **options):
    """Replay the exact link recipe and inspect the supplied executable's instructions."""
    routes = list(routes)
    require(reads or not options.get("group_wire_bounds"), "group bounds require linked read checks")
    require(reads or not options.get("record_bounds"), "record bounds require linked read checks")
    require((records and fixed_regions) or not options.get("byte_stores"),
            "byte stores require fixed record checks")
    require(fixed_regions or not options.get("store_bounds"), "store bounds require fixed region checks")
    require(isinstance(image, bytes) and "_trace" not in options, "expected a linked image")
    trace = _Layout(reads, fixed_regions, records and fixed_regions)
    rebuilt = bundle(routes, _trace=trace, **options)
    require(trace.handlers.keys() == trace.layout.keys() == {s for _, s in routes},
            "missing dispatch handler")
    code = decode(image)
    shared = {}
    if numeric and trace.outlined:
        base = max(v["start"]+v["size"] for v in trace.layout.values())
        entries = [base+pc for pc in trace.outlined]
        shared = dict(zip(entries, entries[1:]+[min(trace.native.values(), default=len(code))]))
    elf_digest = sha256(image).hexdigest()
    incoming = entrances(code)
    handlers = []
    last = 0
    for source, placement in trace.layout.items():
        compiler, expected, blob, typed = trace.handlers[source]
        digest = sha256(blob).hexdigest()
        start, size = placement["start"], placement["size"]
        require(start >= last and 0 < size <= len(code)-start, "overlapping handler")
        last = start + size
        sites = inspect_sites(compiler, expected, code, incoming, **placement)
        keys = inspect_keys(compiler, code, incoming, **placement)
        lookups = inspect_lookups(compiler, code, incoming, **placement)
        passes = []
        if compiler.p.remaining and compiler.p.remaining[2] == "owned_group":
            passes, lookups = lookups, []
        loads = (inspect_reads(compiler, code, incoming, passes=passes, **placement)
                 if isinstance(compiler, ReadCompiler) else None)
        bindings = {site["account"]: site for site in lookups}
        for read in loads or ():
            if read["account"] in bindings:
                scope = bindings[read["account"]]
                require(scope["end"] <= read["base_pc"] < read["pc"] < scope["scope_end"],
                        "scalar read outside lookup binding")
        arrays = inspect_numeric(compiler, code, incoming, shared=shared, **placement) if numeric else None
        check_close_binding(source, compiler.p, sites)
        close = None
        entry = typed.analysis.entry if typed else None
        if ((entry and any(s.op == "close" and len(s.value.node.args) == 3 for s in entry.statements))
                or any(r[0] == "close" and len(r[1].args) == 3 for _, r in compiler.p.body)
                or re.search(r"(?m)^\s*close\s*\([^#\n]*,[^#\n]*,", source)):
            from .check_fixed_close import inspect_close
            require(entry, "missing typed closing entry")
            close = inspect_close(source, typed, compiler, code, incoming, **placement)
        assignments = None
        if records:
            from .check_records import assignments as declared, inspect_records
            assignments = []
            if any(declared(source, fixed_regions=fixed_regions)):
                require(sites, "missing record sites in handler")
                frames = dict(ir_sha256=digest, elf_sha256=elf_digest, optimized=True, sites=sites,
                              scalar_reads=loads)
                assignments = inspect_records(source, blob, typed, frames,
                                              fixed_regions=fixed_regions)["assignments"]
            else:
                require(not any(s.get("store_bytes") == 1 for s in sites), "unclaimed byte store")
        direct = None
        if direct_fields and close is None:
            from .check_fields import inspect_fields
            direct = inspect_fields(source, typed, compiler, code, incoming, sites, passes=passes, **placement)
        handlers.append(dict(selectors=[tag for tag, s in routes if s == source],
                             start=start, size=size, outlined=placement["retained"] is not None,
                             ir_sha256=digest, sites=sites, key_sites=keys, scalar_reads=loads,
                             lookups=lookups, group_passes=passes, numeric_sites=arrays, assignments=assignments,
                             fixed_close=close, direct_fields=direct))
        if compiler.wire_proofs:
            from .check_induction import inspect_wire
            inspect_wire(compiler, code, incoming, start, options, source)
            handlers[-1]["wire_bounds"] = compiler.wire_proofs
    has_keys = any(h["key_sites"] for h in handlers)
    has_writes = any(h["sites"] for h in handlers)
    has_reads = any(h["scalar_reads"] for h in handlers)
    has_arrays = any(h["numeric_sites"] for h in handlers)
    has_lookups = any(h["lookups"] for h in handlers)
    has_groups = any(h["group_passes"] for h in handlers)
    has_close = any(h["fixed_close"] for h in handlers)
    has_direct = any(h["direct_fields"] for h in handlers)
    require(has_keys or has_writes or has_reads or has_arrays or has_lookups or has_groups or has_close or has_direct,
            "no dynamic sites in bundle")
    flow = check_flow(trace, code, incoming)
    uses = {}
    for h in handlers:
        for site in h["numeric_sites"] or ():
            if "callee" in site:
                uses.setdefault((site["callee"], site["pc"]), set()).add(site["call_pc"])
            if "nested_callee" in site:
                uses.setdefault((site["nested_callee"], site["pc"]), set()).add(site["nested_call_pc"])
    for (entry, _), callers in uses.items():
        require(callers == set(incoming.get(entry, ())), "unverified shared numeric caller")
    require(rebuilt == image, "image differs from link recipe")
    scope = "linked " + " and ".join(name for name, present in (
        ("dynamic write frames", has_writes), ("fixed key bounds", has_keys),
        ("fixed close effects", has_close),
        ("fixed field write frames", has_direct),
        ("bounded account lookup", has_lookups),
        ("ordered owned groups", has_groups),
        ("scalar read bounds", has_reads), ("numeric array bounds and bases", has_arrays)) if present)
    return dict(scope=scope, elf_sha256=elf_digest,
                handlers=handlers, flow=flow)
