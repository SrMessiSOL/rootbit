"""Replay a checked CPI against a local recipient that saves the received bytes."""
from importlib.util import find_spec
import unittest

from rb import ir
from rb.compiler import compile_program


RECEIVER = """program receipt_sink
checked integers
input tag:u8 a:u64 b:u64 c:u64 d:u64 tail:u8
account authority signer
account receipt mut owned tag:u8 a:u64 b:u64 c:u64 d:u64 tail:u8
require tag == 254 else 731
receipt.tag = tag
receipt.a = a
receipt.b = b
receipt.c = c
receipt.d = d
receipt.tail = tail
accept
"""

FORWARDER = """program send_receipt
checked integers
input middle:u8
account authority signer
account receipt mut
callee sink "{sink}"
let first = middle - 1
var last:u8 = middle
last = last + 1
invoke(sink,[sign(authority),write(receipt)],[u8(254),keccak256([u8(first),u8(middle),u8(last)]),u8(last)])
accept
"""


@unittest.skipUnless(find_spec("solders"), "signed LiteSVM required")
class ReceiptReplay(unittest.TestCase):
    def test_persist_local_fields_and_restore_on_later_rejection(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.pubkey import Pubkey
        from scale.foundation import extra as e

        sink = Pubkey.from_bytes(bytes([76]) * 32)
        recipient = compile_program(ir.encode(RECEIVER))[0]
        caller = ir.encode(FORWARDER.format(sink=sink))
        # Published Keccak-256("abc") vector. No Rootbit encoder builds the oracle.
        digest = bytes.fromhex("4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")
        payload = b"\xfe" + digest + b"c"
        accounts = {e.FUND: Account(e.CASH, b"", e.SYSTEM),
                    e.STATE: Account(e.CASH, b"\xa5" * len(payload), sink)}
        roles = [AccountMeta(e.FUND, True, False), AccountMeta(e.STATE, False, True)]
        send = Instruction(e.CORE_ID, b"b", [*roles, AccountMeta(sink, False, False)])
        # Reject the second outer instruction only after the first CPI returned.
        reject = Instruction(sink, b"\x00" + payload[1:], roles)
        trace = ((0, 2, sink, (e.FUND, e.STATE), payload),)
        for case in (
            e.Case("persist", accounts, [send], {e.STATE: Account(e.CASH, payload, sink)}, inner=trace),
            e.Case("restore", accounts, [send, reject], {}, 731, inner=trace),
        ):
            tx = e.signed(case)
            for compact in (False, True):
                with self.subTest(case=case.name, compact=compact):
                    image = compile_program(caller, compact_cpi=compact)[0]
                    e.replay(image, case, tx, case.error, dependencies=((sink, recipient),))
