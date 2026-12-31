"""A single opt-in source and code generation policy for all front ends."""
from hashlib import sha256
import json
from types import MappingProxyType

from . import __version__, client, ir
from .compiler import configured_program

NAME = "experimental"
LOWERING = MappingProxyType(dict(skip_quotient_zeros=False, word_quotients=True))
CALLS = MappingProxyType(dict(wire_seeds=True, cpi_slots=True))
CHECKED = MappingProxyType(dict(
    compact_math=True, register_alloc=True, typed_ranges=True, word_proofs=True,
    private_spills=True, path_bounds=True, bounded_ratios=True, compact_ratios=True,
    field_ranges=True, wide_ratio=True, scalar_cleanup=True, relational_bounds=True,
    fixed_layout=True, compact_words=True, frame_registers=True, result_words=True,
    quotient_relations=True, source_reuse=True, extended_bounds=True, frame_values=True,
    flow_values=True, operand_reuse=True, **CALLS,
))

# Decode-first bundles have their own entry ABI. Only options applicable
# to the dispatcher are shared with standalone checked programs.
SCAN_DISPATCH = MappingProxyType(dict(
    typed_ranges=True, compact_math=True, register_alloc=True, scalar_cleanup=True,
    compact_words=True, word_quotients=True, frame_registers=True, source_reuse=True,
    frame_values=True, flow_values=True, operand_reuse=True, decode_first=True,
    compact_scan=True, arity_fallthrough=True,
))
WIDTH_DISPATCH = MappingProxyType(dict(SCAN_DISPATCH, shared_width=True))
ARITY_DISPATCH = MappingProxyType(dict(WIDTH_DISPATCH, reuse_arity=True))
DISPATCH = MappingProxyType(dict(ARITY_DISPATCH, **CALLS))


def digest(raw):
    return sha256(raw).hexdigest()


def prepare(source, metadata, profile=NAME):
    """Lower exactly once. Never infer a language mode from a program name."""
    if profile != NAME:
        raise ValueError("unknown compilation profile")
    blob = ir.encode_typed(source, metadata, **LOWERING)[0]
    options = CHECKED if ir.header(blob)[1] & ir.CHECKED else {}
    return blob, configured_program(blob, **options)


def manifest(blob, compiler, metadata, image):
    checked = compiler.typed_integers
    try:
        abi = client.interface(compiler.p, metadata)
    except client.UnsupportedClient:
        abi_hash = None
    else:
        abi_hash = digest((json.dumps(abi, indent=2) + "\n").encode())
    return dict(profile=NAME, version=__version__, policy="checked" if checked else "standard",
                lowering=dict(LOWERING), options=dict(CHECKED) if checked else {},
                ir_sha256=digest(blob), elf_sha256=digest(image), elf_bytes=len(image),
                abi_sha256=abi_hash)
