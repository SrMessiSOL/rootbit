"""Small sBPFv3 assembler and ELF writer. No external linker."""
from struct import pack

MEMSET = 0x3770FB22    # sol_memset_
LOG_TEXT = 0x207559BD
LOG_PUBKEY = 0x7EF088CA
LOG64 = 0x5C2A3178    # sol_log_64_
FIND_PDA = 0x48504A38  # sol_try_find_program_address
INVOKE = 0xA22B9C85    # sol_invoke_signed_c
SHA256 = 301243782
CURVE_POINT = 2854619082
FP = 10
LOAD = {1: 0x71, 2: 0x69, 4: 0x61, 8: 0x79}
STORE = {1: 0x73, 2: 0x6B, 4: 0x63, 8: 0x7B}
JUMPS = {"==": 0x15, "!=": 0x55, ">": 0x25, ">=": 0x35, "<": 0xa5, "<=": 0xb5}
ALU = {"+": 0x07, "-": 0x17, "*": 0x27, "/": 0x37, "|": 0x47,
       "&": 0x57, "^": 0xa7, "%": 0x97}


class Assembler:
    def __init__(self):
        self.insns, self.labels, self.failures = [], {}, {}
        self.repeat_bounds = {}
        self.frame = self.peak = self.unique = 0

    def reserve(self, size):
        self.frame += (size + 7) & ~7
        if self.frame > 4096:
            raise ValueError("program exceeds one 4096-byte stack frame")
        self.peak = max(self.peak, self.frame)
        return -self.frame

    def emit(self, op, dst=0, src=0, off=0, imm=0, text=""):
        if len(self.insns) >= 32000:
            raise ValueError("program exceeds the 32,000-slot compiler limit")
        self.insns.append((op, dst, src, off, imm, text))

    def label(self):
        self.unique += 1
        return f"L{self.unique}"

    def mark(self, name):
        self.labels[name] = len(self.insns)

    def error(self, code):
        return self.failures.setdefault(code, f"error_{code}")

    def jump(self, label):
        self.emit(0x05, off=label, text=f"ja {label}")

    def branch(self, op, dst, rhs, label, *, reg=False):
        arg = f"r{rhs}" if reg else str(rhs)
        self.emit(JUMPS[op] + (8 if reg else 0), dst, rhs if reg else 0, label,
                  0 if reg else rhs, f"if r{dst} {op} {arg} goto {label}")

    def check(self, op, dst, rhs, code, *, reg=False):
        """Fail when the specified comparison is true."""
        self.branch(op, dst, rhs, self.error(code), reg=reg)

    def mov(self, dst, src):
        if dst != src:
            self.emit(0xbf, dst, src, text=f"mov r{dst}, r{src}")

    def const(self, dst, n):
        if -(1 << 31) <= n < (1 << 31):
            self.emit(0xb7, dst, imm=n, text=f"mov r{dst}, {n}")
        else:
            self.emit(0x18, dst, imm=n & 0xffffffff, text=f"lddw r{dst}, {n:#x}")
            self.emit(0, imm=n >> 32, text="   high word")

    def alu(self, op, dst, arg, *, reg=False):
        value = f"r{arg}" if reg else str(arg)
        self.emit(ALU[op] + (8 if reg else 0), dst, arg if reg else 0,
                  imm=0 if reg else arg, text=f"r{dst} {op}= {value}")

    def pointer(self, dst, base, off):
        self.mov(dst, base)
        if off:
            self.alu("+", dst, off)

    def load(self, dst, base, off=0, size=8):
        self.emit(LOAD[size], dst, base, off, text=f"ld{size*8} r{dst}, [r{base}{off:+d}]")

    def store(self, base, off, src, size=8):
        self.emit(STORE[size], base, src, off, text=f"st{size*8} [r{base}{off:+d}], r{src}")

    def syscall(self, number):
        self.emit(0x85, imm=number, text="call " + {SHA256: "sol_sha256", CURVE_POINT: "sol_curve_validate_point", FIND_PDA: "sol_try_find_program_address",
                                                   INVOKE: "sol_invoke_signed_c", MEMSET: "sol_memset_", LOG_TEXT: "sol_log_", LOG_PUBKEY: "sol_log_pubkey", LOG64: "sol_log_64_"}[number])

    def finish(self, status):
        self.const(0, status)
        self.emit(0x95, text="exit")

    def link(self):
        self.finish(0)
        for status, name in self.failures.items():
            self.mark(name)
            self.finish(status)
        if getattr(self,'ratios',None):
            from .ratio import append
            self.sections.append(('shared wide arithmetic',len(self.insns)))
            append(self)
        if hasattr(self, 'leaves'):
            from .leaf import append
            append(self)
        return self.encode_linked()

    def encode_linked(self):
        code = bytearray()
        listing = []
        labels = {}
        for name, pc in self.labels.items():
            labels.setdefault(pc, []).append(name)
        for pc, (op, dst, src, off, imm, text) in enumerate(self.insns):
            if isinstance(off, str):
                off = self.labels[off] - pc - 1
                if off < 0 and pc not in self.repeat_bounds:
                    raise ValueError("backward branch")
            word = pack("<BBhI", op, (src << 4) | dst, off, imm & 0xffffffff)
            code.extend(word)
            listing.extend(name + ":" for name in labels.get(pc, []))
            listing.append(f"{pc:05d}  {word.hex(' ')}   {text}")
        return bytes(code), "\n".join(listing) + "\n"


def elf(code):
    entry = 1 << 32
    hdr = pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 3, 247, 1, entry, 64, 0,
               3, 64, 56, 1, 0, 0, 0)
    seg = pack("<IIQQQQQQ", 1, 1, 120, entry, entry, len(code), len(code), 8)
    return hdr + seg + code
