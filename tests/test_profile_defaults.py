"""Release contract for public build policies. Also runs without VM or solver."""
from inspect import signature
import unittest

from rb import ir
from rb.checks.effect_cli import OPTIONS
from rb.compiler import Compiler, compile_program, configured_program
from rb.dispatch import bundle
from rb.language import Program

import test_cpi_writes as transfer
import test_group_strides as records
import test_group_wire as groups


# These switches alter code generation or ABI behavior. Enabling a default
# requires a separate review of this contract, even if research CI is green.
MATH = ("wide_ratio", "compact_ratios", "path_bounds", "bounded_ratios")
LINK = dict(group_fallback=False, group_input_strides=None,
            group_wire_bounds=False, runtime_cpi_writes=None,
            writable_after_guards=False, byte_stores=False)


class DefaultPolicy(unittest.TestCase):
    def test_configuration_cannot_change_signature_or_defaults(self):
        self.assertEqual(signature(compile_program), signature(configured_program))
        from rb import build_profile
        source = "program example\ninput amount:u64\naccount state signer mut owned value:u64\nstate.value = amount\naccept\n"
        blob, compiler = build_profile.prepare(source, {})
        self.assertEqual(blob, ir.encode(source))
        self.assertEqual(compiler.build(), compile_program(blob))
        with self.assertRaisesRegex(ValueError, "unknown compilation profile"):
            build_profile.prepare(source, {}, "unknown")

    def test_scalar_and_relational_passes_are_opt_in(self):
        for api in (compile_program, bundle):
            self.assertIs(signature(api).parameters["scalar_cleanup"].default, False)
        self.assertIs(signature(compile_program).parameters["relational_bounds"].default, False)
        self.assertIs(signature(compile_program).parameters["fixed_layout"].default, False)
        compiler = Compiler(Program(ir.encode(records.RESET)))
        self.assertIs(compiler.scalar_cleanup, False)
        self.assertIs(compiler.relational_bounds, False)
        self.assertIs(compiler.fixed_layout, False)

    def test_public_switches_require_an_explicit_choice(self):
        self.assertIs(signature(bundle).parameters["arity_fallthrough"].default, False)
        self.assertIs(signature(bundle).parameters["shared_width"].default, False)
        self.assertIs(signature(bundle).parameters["reuse_arity"].default, False)
        for api in (compile_program, bundle):
            for name in (*MATH, "compact_cpi", "inline_bump", "word_proofs"):
                self.assertIs(signature(api).parameters[name].default, False, name)
        for name, expected in LINK.items():
            self.assertIs(signature(bundle).parameters[name].default, expected, name)
        self.assertFalse(set(LINK) & OPTIONS)
        compiler = Compiler(Program(ir.encode(records.RESET)))
        self.assertIs(compiler.byte_stores, False)
        self.assertIsNone(compiler.wire_stride)
        self.assertEqual(compiler.runtime_cpi_writes, frozenset())
        for name in (*MATH, "inline_bump", "compact_cpi", "word_proofs"):
            self.assertIs(getattr(compiler, name), False, name)

    def test_no_implicit_group_routing(self):
        policy = dict(groups.FLAGS)
        del policy["group_fallback"]
        with self.assertRaisesRegex(ValueError, "unambiguous"):
            bundle(groups.ROUTES, **policy)
        self.assertTrue(bundle(groups.ROUTES, **groups.FLAGS))

    def test_wire_bounds_are_opt_in_even_with_a_stride(self):
        routes = [(4, records.SAMPLES)]
        flags = dict(records.FLAGS, typed_ranges=True)
        ordinary = bundle(routes, **flags)
        self.assertEqual(ordinary, bundle(routes, **flags, group_wire_bounds=False))
        self.assertNotEqual(ordinary, bundle(routes, **flags, group_wire_bounds=True))

    def test_entry_checks_are_not_replaced_by_terminal_checks(self):
        routes = [(70, transfer.SOURCE)]
        ordinary = bundle(routes, decode_first=True)
        self.assertEqual(ordinary, bundle(routes, decode_first=True, runtime_cpi_writes={}))
        self.assertNotEqual(ordinary, transfer.compile_transfer())
