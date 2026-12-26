"""Check dynamic write frames in an exact, linked sBPF image."""

from hashlib import sha256
from rb.dispatch import bundle
from tools.check_writes import TracedCompiler, check_close_binding, decode, entrances, inspect_sites, require, target


class _Layout:
    def __init__(self):
        self.handlers = {}
        self.layout = {}

    def compiler(self, source, blob, typed, program):
        require(source not in self.handlers, "repeated dispatch compilation")
        compiler = TracedCompiler(program)
        compiler.ranges = []
        expected = [(i, site) for i, (_, words) in enumerate(program.body)
                    if (site := target(words)) is not None]
        self.handlers[source] = (compiler, expected, blob, typed)
        return compiler

    def place(self, source, start, size, retained):
        require(source not in self.layout, "repeated dispatch placement")
        self.layout[source] = dict(start=start, size=size, retained=retained)


def check_bundle(routes, image, *, records=False, **options):
    """Replay the exact link recipe and inspect the supplied executable's instructions."""
    routes = list(routes)
    require(isinstance(image, bytes) and "_trace" not in options, "expected a linked image")
    trace = _Layout()
    rebuilt = bundle(routes, _trace=trace, **options)
    require(trace.handlers.keys() == trace.layout.keys() == {s for _, s in routes},
            "missing dispatch handler")
    code = decode(image)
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
        check_close_binding(source, compiler.p, sites)
        assignments = None
        if records:
            from tools.check_records import assignments as declared, inspect_records
            assignments = []
            if any(declared(source)):
                require(sites, "missing record sites in handler")
                frames = dict(ir_sha256=digest, elf_sha256=elf_digest, optimized=True, sites=sites)
                assignments = inspect_records(source, blob, typed, frames)["assignments"]
        handlers.append(dict(selectors=[tag for tag, s in routes if s == source],
                             start=start, size=size, outlined=placement["retained"] is not None,
                             ir_sha256=digest, sites=sites, assignments=assignments))
    require(any(h["sites"] for h in handlers), "no dynamic writes in bundle")
    require(rebuilt == image, "image differs from link recipe")
    return dict(scope="linked dynamic write frames", elf_sha256=elf_digest,
                handlers=handlers)
