"""Lower Rootbit's checked, bounded statements to direct Solana sBPF."""
import ast
from .checked_wide import ProductWord, emit_product, product_value, specialize
from . import groups, interfaces, opt, schedule, tlv, terminal
from .collections import AT as INDEXED_ACCESS, KEY_AT
from .effects import check_signers, cpi_role, register_role
from .language import Program, SPL, SPL22, SIZES, address, check, expression
from .sbpf import Assembler, FP, FIND_PDA, INVOKE, elf, SHA256, CURVE_POINT

OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Mod: "%",
       ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^"}
FALSE = {ast.Eq: "!=", ast.NotEq: "==", ast.Lt: ">=", ast.LtE: ">",
         ast.Gt: "<=", ast.GtE: "<"}


def _word_bound(node):
    """Upper bound conditional on the checked expression succeeding."""
    if isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value <= opt.MAX:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.right, ast.Constant):
        d = node.right.value
        if type(d) is int and 1 <= d <= opt.MAX:
            if isinstance(node.op, ast.Mod):
                return d - 1
            if isinstance(node.op, ast.Div):
                return opt.MAX // d
    return opt.MAX


class Compiler(Assembler):
    def token_state(self,a):
        self.load(2,1,196,1)
        if "allow_frozen" in a.flags:
            self.check("==",2,0,7)
            self.check(">",2,2,7)
        else:
            self.check("!=",2,1,7)

    def __init__(self, program, optimize=True):
        super().__init__()
        self.p = program
        self.group_bounds=set()
        self.in_group = False
        self.wire_stride = None
        self.wire_sites = {}
        self.wire_proofs = []
        self.abi_errors={}
        self.unused_alias_pairs = None
        self.allow_trailing_input = False
        self.borsh = None
        self.dispatch_tail = False
        # Only the linker may supply this fact. A standalone entry must
        # load and check the account count from the loader record itself.
        self._entry_arity = None
        self.owner_before_size = False
        self.header_rules = ()
        self.header_rows = ()
        self.outlining = False
        self.slot_reuse = {}
        self.ordered_pdas = set()
        self.token_creation = None
        self.runtime_cpi_writes = frozenset()
        self.created=set()
        self.derived=set()
        self.ratios = set()
        self.scaled_sites = {}
        self.compact_errors = False
        self.short_power = optimize
        self.fast_returns = optimize
        self.specialize = optimize
        self.live_alloc = False
        self.paired = False
        self.adaptive = False
        self.global_alloc = False
        self.tuned = False
        self.precision = False
        self.compact_wide=False
        self.compact_ratios = False
        self.path_bounds = self.bounded_ratios = False
        self.lowered_ratio = False
        self.path = None
        self.relational = None
        self.relational_bounds = False
        self.quotient_relations = False
        self.extended_bounds = False
        self.relational_report = None
        self.compact_math = False
        self.register_alloc = False
        self.scalar_cleanup = False
        self.compact_words = False
        self.frame_registers = False
        self.source_reuse = False
        self.frame_values = False
        self.shift_pairs = False
        self.flow_values = False
        self.operand_reuse = False
        self.private_spills = False
        self.field_ranges = False
        self.field_facts = None
        self.input_loads = {}
        self.typed_ranges = False
        self.word_proofs = False
        self.prefix_loops = False
        self.packed_loads = False
        self.inline_bump = False
        self.compact_cpi = False
        self.wire_seeds = False
        self.cpi_slots = False
        self.writable_guard = None
        self.wide_ratio = False
        self.tail_zero = False
        self.zero_windows = {}
        self.expired_loop_slots = {}
        self.prefix_guards = {}
        self.record_bounds = False
        self.store_bounds = False
        self.byte_stores = False
        self.fixed_layout = False
        self.result_words = False
        self.fixed_store_checks = []
        self.native_facts = self.native_env = None
        self.intervals = None
        self.counted_input = None
        self.fused=False
        self.optimize = optimize
        self.late = optimize
        self.relative = {}
        self.ready_descriptors = set()
        self.ata_calls = ()
        self.reg_input = False
        self.selection = None
        self.sections = []
        self.cached_key = None
        self.locals, self.signed = {}, {}
        self.blocks = []
        self.in_data = self.reserve(8)
        self.pid = self.reserve(8)
        self.fixed = None
        self.visits = 0
        self.loops = []
        self.native_loops = any(w[0] in ("for", "while") for _, w in program.body)
        # Straight-line facts, register lifetimes and late rewrites have
        # not been proved across a back edge. Keep stack-based lowering.
        self.indexed = any(
            t in (INDEXED_ACCESS, KEY_AT) or (isinstance(t,ast.expr) and any(
                isinstance(x,ast.Name) and x.id in (INDEXED_ACCESS, KEY_AT) for x in ast.walk(t)))
            for _,row in program.body for t in row)
        self.indexed |= any(isinstance(x, ast.Name) and x.id in (INDEXED_ACCESS, KEY_AT)
                            for _, _, seeds in program.pdas for seed in seeds for x in ast.walk(seed))
        self.typed_integers = program.checked_integers
        self.modern = optimize and program.binary_ir and not (self.native_loops or self.indexed or self.typed_integers)
        self.facts = {}
        self.proof_facts = {k: (0,255 if t=="u8" else opt.MAX)
                            for k,(_,t) in program.inputs.items() if t!="pubkey"}
        self.pinned = {}
        self.free = list(range(6+len(program.accounts),10)) if self.modern and not any(w[0]=="invoke" for _,w in program.body) else []
        self.uses = set()
        if self.modern:
            for _,row in program.body:
                if row[0]=="__rbi_store64":
                    self.uses.update(t for t in row if isinstance(t,str))
                for t in row:
                    if isinstance(t,ast.expr):
                        self.uses.update(x.id for x in ast.walk(t) if isinstance(x,ast.Name))

    record_bias=0

    def error(self, code):
        return super().error(1 if self.compact_errors and code < 16 else code)

    def load(self,dst,base,off=0,size=8):
        super().load(dst,base,off+(self.record_bias if base==1 else 0),size)

    def load_input(self, dst, base, off, size=8):
        """Account or instruction bytes in the loader buffer, never a frame read."""
        self.load(dst, base, off, size)
        if self.private_spills or self.frame_registers:
            # Retain the object itself. Scheduling may delete, move or replace
            # instructions. A replacement must not inherit a stale PC or id.
            insn = self.insns[-1]
            self.input_loads[id(insn)] = insn

    def store(self,base,off,src,size=8):
        super().store(base,off+(self.record_bias if base==1 else 0),src,size)

    def account(self, name):
        if self.selection and self.selection[0].name == name:
            return self.selection[0]
        if getattr(self,"in_group",False) and name in self.p.group:return self.p.group[name]
        check(name in self.p.accounts, f"unknown account '{name}'")
        check(not self.p.accounts[name].alias,"use the canonical account, not its alias")
        return self.p.accounts[name]

    def base(self, a, scratch=5):
        if a.reg is not None:
            return a.reg
        self.load(scratch, FP, a.slot)
        return scratch

    def key_constant(self, base, offset, data, status):
        # During record parsing r1 is the cursor, r2 the only scratch.
        # Keep four words live until another literal key replaces them.
        keep = self.optimize and base == 1
        for word, reg in zip(range(0, 32, 8), (0, 3, 4, 5) if keep else (3,)*4):
            self.load(2, base, offset + word)
            literal = int.from_bytes(data[word:word+8], "little")
            # Outside the header cache a word that fits the signed immediate
            # needs no separate register. Preserve all four ordered checks.
            if self.optimize and not keep and literal < 1 << 31:
                self.check("!=", 2, literal, status)
                continue
            if not keep or data != self.cached_key:
                self.const(reg, literal)
            self.check("!=", 2, reg, status, reg=True)
        self.cached_key = data if keep else None

    def compare_keys(self, first, second, fail, equal=True):
        # Two base registers must remain valid while r2 and r3 hold the words.
        done = self.label()
        for word in range(0, 32, 8):
            self.load(2, first[0], first[1] + word)
            self.load(3, second[0], second[1] + word)
            self.branch("!=", 2, 3, fail if equal else done, reg=True)
        if not equal:
            self.jump(fail)
            self.mark(done)

    def size_conflicts(self):
        """Share a failure path only across roles with identical error codes."""
        conflicts = {}
        if self.owner_before_size:
            for a in self.p.accounts.values():
                if ("owned" in a.flags and "grow" not in a.flags
                        and (a.size is not None or a.minimum)):
                    owner = self.abi_errors.get("owner." + a.name, 9)
                    size = self.abi_errors.get("size." + a.name, 6)
                    if owner != size:
                        conflicts.setdefault((owner, size), []).append(a.name)
        result = {}
        for names in conflicts.values():
            failure = self.label()
            for name in names:
                result[name] = (failure, names[-1])
        return result

    def wire_live(self):
        """Prove both decode-first arguments survive the emitted entry prefix."""
        from .registers import ARITH, BRANCH, READ, WRITE
        # Check every instruction on every path, even unrelated error
        # exits. Calls, unknown effects and any definition kill the fact.
        for op, dst, *_ in self.insns:
            if op in BRANCH or op in WRITE:
                continue
            if dst in (3, 5) or not (op in ARITH or op in READ or op in (0xbf, 0xb7)):
                return False
        return True

    def check_size(self, a, conflicts):
        """Return whether this path needs the saved length address."""
        size = self.abi_errors.get("size." + a.name, 6)
        bad, good, limit = ("!=", "==", a.size) if a.size is not None else ("<", ">=", a.minimum)
        if a.name not in conflicts:
            self.check(bad, 2, limit, size)
            return False
        fail, last = conflicts[a.name]
        if a.name != last:
            self.branch(bad, 2, limit, fail)
            return False
        valid = self.label()
        self.branch(good, 2, limit, valid)
        self.mark(fail)
        # Only full account headers reach this path. r1 is the failing
        # cursor. Locate the PID from the dispatcher's real input boundary,
        # never from the invalid record's declared size. All paths exit.
        live = self.wire_live()
        if live:
            # r3 points to the length. r5 holds the actual byte count,
            # including any trailing bytes. r3 is scratch in compare_keys.
            self.alu("+", 5, 3, reg=True)
            base = 5
        else:
            self.load(4, FP, self.in_data)
            self.load(3, 4)
            self.alu("+", 4, 3, reg=True)
            base = 4
        owner = self.abi_errors.get("owner." + a.name, 9)
        self.compare_keys((1, 40), (base, 8), self.error(owner))
        self.jump(self.error(size))
        self.mark(valid)
        return not live

    def parse_input(self):
        if self._entry_arity is None:
            self.load(2, 1)
        self.tail_used=False
        if self.p.remaining or any(a.alias or a.pinned or a.interface or "token_interface" in a.flags for a in self.p.accounts.values()):
            check(self.typed_integers,"interfaces require checked integers")
        conflicts = self.size_conflicts()
        if self._entry_arity is not None:
            check(not self.insns and self._entry_arity == len(self.p.accounts)
                  and not self.dispatch_tail and not self.p.remaining,
                  "expected exact dispatcher arity at handler entry")
        elif self.dispatch_tail:
            # The validated dispatcher passed the data length address in r3.
            self.store(FP, self.in_data, 3)
            self.check("<", 2, len(self.p.accounts), self.abi_errors.get("accounts", 1))
        elif self.p.remaining:interfaces.count(self,len(self.p.accounts),self.p.remaining[1])
        elif "missing_accounts" in self.abi_errors:
            # A raw handler can distinguish an incomplete prefix without
            # accepting a trailing role or changing its existing error.
            complete = self.label()
            self.branch("==", 2, len(self.p.accounts), complete)
            self.check("<", 2, len(self.p.accounts), self.abi_errors["missing_accounts"])
            self.jump(self.error(1))
            self.mark(complete)
        else:self.check("!=", 2, len(self.p.accounts), 1)
        saved, needed = None, False
        if conflicts and not self.dispatch_tail:
            # The verified account count prefix only touches r2. Save r3
            # after it, before key comparisons can reuse the register.
            saved = len(self.insns)
            self.store(FP, self.in_data, 3)
        self.alu("+", 1, 8)
        executables={}
        dynamic=[]
        for i, a in enumerate(self.p.accounts.values()):
            if a.alias:
                check(self.typed_integers,"aliases require checked integers")
                self.load(2,1,0,1)
                self.check("!=",2,list(self.p.accounts).index(a.alias),self.abi_errors.get("alias",2))
                # An alias is an ABI constraint, not a second usable reference.
                self.alu("+",1,8)
                continue
            if a.pinned:
                check(self.typed_integers,"pinned keys require checked integers")
                self.key_constant(1,8,a.pinned,self.abi_errors.get("target." + a.name, 5))
            if self.typed_integers and a.target is not None:
                if a.target in executables:
                    index,first=executables[a.target]
                    self.load(2,1,0,1)
                    self.check("!=",2,index,self.abi_errors.get("callee",2))
                    a.reg,a.slot=first.reg,first.slot
                    self.alu("+",1,8)
                    continue
                executables[a.target]=(i,a)
            skip=None
            if i>=4:a.slot=self.reserve(8)
            if "token_interface" in a.flags and dynamic:
                full,skip=self.label(),self.label()
                self.load(2,1,0,1)
                self.branch("==",2,255,full)
                for index,first in dynamic:
                    nxt=self.label()
                    self.branch("!=",2,index,nxt)
                    ptr=self.base(first)
                    if i<4:self.mov(6+i,ptr)
                    else:self.store(FP,a.slot,ptr)
                    self.alu("+",1,8)
                    self.jump(skip)
                    self.mark(nxt)
                self.jump(self.error(5))
                self.mark(full)
                self.cached_key=None
            # Only prior validated executable records may use the short form.
            # The first ABI record cannot refer back to another account.
            if i or not (self.late and (self.modern or (self.indexed and self.p.binary_ir and not self.typed_integers))):
                self.load(2, 1, 0, 1)
                if self.unused_alias_pairs is not None:
                    for previous, name in enumerate(list(self.p.accounts)[:i]):
                        pair = f"alias.{a.name}.{name}"
                        if pair in self.abi_errors:
                            self.check("==", 2, previous, self.abi_errors[pair])
                            self.unused_alias_pairs.discard(pair)
                self.check("!=", 2, 255, self.abi_errors.get("alias",2))
            if i < 4:
                a.reg = 6 + i
                self.mov(a.reg, 1)
            else:
                self.store(FP, a.slot, 1)
            if self.token_creation:
                # Resolve the canonical address before permission checks.
                # Advance by the actual ABI length until layouts are checked.
                self.load(2, 1, 80)
                self.alu("+", 2, 10336 + 7)
                self.alu("&", 2, -8)
                self.alu("+", 1, 2, reg=True)
                continue
            permissions = (("signer", 1), ("mut", 2))
            for flag, offset in (reversed(permissions) if self.header_rules else permissions):
                if flag == "mut" and self.writable_guard is not None:
                    # This ABI checks writable constraints after a validated
                    # read-only prefix. All exits before that point reject.
                    continue
                # With runtime_data, Solana checks the final data delta at return.
                if flag == "mut" and "runtime_data" in a.flags:
                    continue
                if flag == "mut" and a.name in self.runtime_cpi_writes:
                    # An unconditional CPI requests write access on every success path.
                    continue
                if flag in a.flags:
                    self.load(2, 1, offset, 1)
                    self.check("!=", 2, 1, self.abi_errors.get(flag+"."+a.name,2 + offset))
            if "rentvar" in a.flags:
                self.key_constant(1,8,address("SysvarRent111111111111111111111111111111111"),5)
            if "clockvar" in a.flags:
                self.key_constant(1,8,address("SysvarC1ock11111111111111111111111111111111"),5)
            if "token_interface" in a.flags:
                interfaces.program(self)
                self.load(2,1,3,1)
                self.check("!=",2,1,5)
                dynamic.append((i,a))
            if a.target:
                status = self.abi_errors.get("target." + a.name, 5)
                self.key_constant(1, 8, a.target, status)
                self.load(2, 1, 3, 1)
                self.check("!=", 2, 1, status)
            self.load(2, 1, 80)
            if "fresh" in a.flags:
                check(self.typed_integers and a.flags=={"fresh","mut"} and a.size is not None,"fresh requires checked fixed mutable data")
                self.check("!=",2,0,6)
                self.load(2,1,72)
                self.check("!=",2,0,6)
                self.key_constant(1,40,bytes(32),9)
                self.alu("+",1,10336)
            elif a.size is not None:
                needed |= self.check_size(a, conflicts)
                if self.header_rules and i == 0:
                    from .header_guards import emit
                    emit(self, a)
                if "rentvar" in a.flags:
                    # Only the unit exemption multiplier is modeled.
                    self.load(2,1,96)
                    self.const(3,0x3ff0000000000000)
                    self.check("!=",2,3,6,reg=True)
                    self.cached_key=None
                if "token" in a.flags:
                    self.key_constant(1, 40, address(SPL), self.abi_errors.get("owner."+a.name,7))
                    self.token_state(a)
                self.alu("+", 1, 10336 + ((a.size + 7) & ~7))
            else:
                if a.grow_from is not None:
                    self.check("!=", 2, a.grow_from, self.abi_errors.get("size."+a.name,6))
                if a.minimum and "grow" not in a.flags:
                    needed |= self.check_size(a, conflicts)
                if a.interface:interfaces.parse_asset(self,a)
                if "mint2022" in a.flags:
                    self.check("<",2,82,7)
                    self.check("==",2,355,7)
                    self.key_constant(1,40,address(SPL22),self.abi_errors.get("owner."+a.name,7))
                    self.load(2,1,133,1)
                    self.check("!=",2,1,7)
                    self.load(2,1,80)
                    plain=self.label()
                    self.branch("==",2,82,plain)
                    self.check("<",2,166,7)
                    self.load(2,1,253,1)
                    self.check("!=",2,1,7)
                    self.load(2,1,80)
                    self.mark(plain)
                if "token2022" in a.flags:
                    self.check("<",2,165,7)
                    self.check("==",2,355,7)
                    self.key_constant(1,40,address(SPL22),self.abi_errors.get("owner."+a.name,7))
                    self.token_state(a)
                    base_only=self.label()
                    self.load(2,1,80)
                    self.branch("==",2,165,base_only)
                    self.load(2,1,253,1)
                    self.check("!=",2,2,7)
                    self.load(2,1,80)
                    self.mark(base_only)
                # Aligned ABI. Header 88 + 10 KiB realloc padding + 8 rent.
                self.alu("+", 2, 10336 + 7)
                self.alu("&", 2, -8)
                self.alu("+", 1, 2, reg=True)
            if skip is not None:
                self.mark(skip)
                self.cached_key=None
        if saved is not None and not needed:
            schedule.compact(self, {saved})
        if self.p.group:groups.parse(self)
        elif self.p.remaining and self.p.remaining[2] == "lookup":
            from .lookup import parse_tail
            parse_tail(self, self.p.remaining[1])
        elif self.p.remaining:interfaces.tail(self,self.p.remaining[1])
        for a in self.p.accounts.values():
            if a.interface:
                self.compare_keys((self.base(a,4),40),(self.base(self.account(a.interface),5),8),self.error(self.abi_errors.get("owner."+a.name,7)))
        if self.dispatch_tail:
            self.load(1, FP, self.in_data)
        self.load(2, 1)
        bad = self.abi_errors.get("instruction", 8)
        if self.counted_input:
            off, header, stride, minimum = self.counted_input
            self.check("<", 2, header + stride * minimum, bad)
            self.check(">", 2, self.p.input_size, bad)
            self.load(3, 1, 8 + off, 1)
            self.alu("*", 3, stride)
            self.alu("+", 3, header)
            self.check("!=", 2, 3, bad, reg=True)
        else:
            self.check("<" if self.allow_trailing_input else "!=", 2, self.p.input_size, bad)
        self.alu("+", 1, 8)
        self.store(FP, self.in_data, 1)
        if self.allow_trailing_input or self.counted_input:
            self.alu("+",1,2,reg=True)
        elif self.p.input_size:
            self.alu("+", 1, self.p.input_size)
        self.store(FP, self.pid, 1)
        if self.token_creation:
            from .token_pda import validate
            validate(self, self.token_creation)
            return
        for i, a in enumerate(self.p.accounts.values()):
            if "owned" in a.flags and not (i == 0 and self.header_rules):
                self.compare_keys((self.base(a), 40), (1, 0), self.error(self.abi_errors.get("owner."+a.name,9)))

        # Parse all ABI pointers at their original lengths before resizing.
        for a in self.p.accounts.values():
            if "grow" not in a.flags:continue
            check(self.typed_integers and 0<a.minimum<=10240,"unsupported growth span")
            base=self.base(a,5)
            done,loop=self.label(),self.label()
            self.load(2,base,80)
            self.branch(">=",2,a.minimum,done)
            self.mov(3,base)
            self.alu("+",3,2,reg=True)
            self.const(4,0)
            self.mark(loop)
            self.store(3,88,4,1)
            self.alu("+",3,1)
            self.alu("+",2,1)
            self.repeat_bounds[len(self.insns)]=a.minimum-1
            self.branch("<",2,a.minimum,loop)
            self.store(base,80,2)
            self.mark(done)

    def field(self, node):
        check(isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name),
              "expected account.field")
        a = self.account(node.value.id)
        check("fresh" not in a.flags or a.name in self.created or node.attr=="key","fresh data requires create_pda first")
        off, kind = a.lookup(node.attr)
        return a, off, kind

    def relative_base(self,a,off,scratch=5):
        if a.name in self.relative:
            reg,delta=self.relative[a.name]
            if delta<=32767-80 and off+delta<=32767-31:return reg,off+delta
        return self.base(a,scratch),off

    @staticmethod
    def indexed_key(node):
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == KEY_AT)

    def key(self, node, scratch):
        if self.indexed_key(node):
            off, _ = self.indexed_address(node, key=True, scratch=scratch)
            return scratch, off
        if isinstance(node, ast.Attribute):
            a, off, kind = self.field(node)
            if kind == "pubkey":
                return self.relative_base(a,off,scratch)
        if isinstance(node, ast.Name) and node.id in self.p.inputs:
            off, kind = self.p.inputs[node.id]
            if kind == "pubkey":
                self.load(scratch, FP, self.in_data)
                return scratch, off
        return None

    def frame_const(self, offset, value):
        if self.optimize and -(1 << 31) <= value < (1 << 31):
            self.emit(0x7a, FP, off=offset, imm=value, text=f"st64 [r10{offset:+d}], {value}")
        else:
            self.const(2, value)
            self.store(FP, offset, 2)

    def frame_ptr(self, offset, base, delta):
        self.pointer(2, base, delta)
        self.store(FP, offset, 2)

    def derive(self, name, seeds, *, signing_only=False):
        root,_,member=name.partition(".")
        a = self.account(root)
        if member:
            check(self.typed_integers and a.lookup(member)[1]=="pubkey","PDA field must be pubkey")
        check(name not in self.derived and "token_interface" not in a.flags and not a.target, "duplicate PDA or executable target")
        if not signing_only:
            self.derived.add(name)
        other=None
        if seeds and isinstance(seeds[0],ast.Call) and isinstance(seeds[0].func,ast.Name) and seeds[0].func.id=='program_id':
            arg=seeds[0]
            check(self.typed_integers and len(seeds)>1 and len(arg.args)==1 and isinstance(arg.args[0],ast.Constant),"expected literal PDA program")
            other=self.reserve(32)
            raw=address(arg.args[0].value)
            for j in range(0,32,8):self.frame_const(other+j,int.from_bytes(raw[j:j+8],"little"))
            seeds=seeds[1:]
        explicit=None
        if seeds and isinstance(seeds[-1],ast.Call) and ast.unparse(seeds[-1].func)=="explicit_bump":
            args=seeds[-1].args
            check(self.typed_integers and not seeds[-1].keywords and len(args)==1,
                  "expected explicit_bump(u8)")
            explicit=args[0]
            if isinstance(explicit, ast.Attribute):
                account, _, kind = self.field(explicit)
                check("owned" in account.flags and explicit.attr in account.fields and kind == "u8",
                      "expected owned u8 bump field")
            else:
                check(isinstance(explicit, ast.Name) and explicit.id in self.p.inputs
                      and self.p.inputs[explicit.id][1] == "u8", "expected explicit_bump(input_u8)")
            seeds=seeds[:-1]
        # The canonical bump search runs before statement loops and depends
        # only on the prologue. Keep loop bodies on the stack-based path.
        fast = (self.optimize and self.p.binary_ir and not self.typed_integers
                and self.frame < 3000)
        inline = (self.inline_bump and self.optimize and self.typed_integers
                  and explicit is not None and other is None and not signing_only
                  and not member and len(seeds) <= 15 and self.frame < 3000)
        descriptors = self.reserve(16 * (len(seeds) + (3 if fast or inline else 1)))
        bump = self.reserve(8)
        if other is None and not member and not signing_only:
            self.signed[name] = (descriptors, len(seeds) + 1, bump)
        for i, seed in enumerate(seeds):
            desc = descriptors + i * 16
            if isinstance(seed, ast.Constant) and isinstance(seed.value, str):
                data = seed.value.encode()
                size = len(data)
                check(1 <= size <= 32, "PDA string seed must be 1..32 bytes")
                address_slot = self.reserve(size)
                for j in range(0, size, 8):
                    self.frame_const(address_slot + j, int.from_bytes(data[j:j+8], "little"))
                self.frame_ptr(desc, FP, address_slot)
            elif isinstance(seed,ast.Call) and ast.unparse(seed.func)=="select_key":
                check(other is not None and len(seed.args)==3 and not seed.keywords and all(isinstance(x,ast.Name) for x in seed.args),"expected select_key(local,account,account)")
                cond,yes,no=seed.args
                check(cond.id in self.locals and not self.locals[cond.id][1],"expected immutable selection")
                self.load(2,FP,self.locals[cond.id][0])
                alt,end=self.label(),self.label()
                self.branch("==",2,0,alt)
                self.frame_ptr(desc,self.base(self.account(yes.id)),8)
                self.jump(end)
                self.mark(alt)
                self.frame_ptr(desc,self.base(self.account(no.id)),8)
                self.mark(end)
                size=32
            elif isinstance(seed,ast.Call) and ast.unparse(seed.func)=="key_from_data":
                check(other is not None and len(seed.args)==2 and not seed.keywords and isinstance(seed.args[0],ast.Name),"expected external data seed")
                src=self.base(self.account(seed.args[0].id))
                pos=ast.literal_eval(seed.args[1])
                check(type(pos) is int and 0<=pos<=32000,"invalid data seed offset")
                self.load(2,src,80)
                self.check("<",2,pos+32,13)
                self.frame_ptr(desc,src,88+pos)
                size=32
            elif isinstance(seed,ast.Call) and ast.unparse(seed.func)=="key_bytes":
                check(self.typed_integers and len(seed.args)==1 and not seed.keywords,"expected key_bytes(literal)")
                data=address(ast.literal_eval(seed.args[0]))
                size=32
                slot=self.reserve(size)
                for j in range(0,size,8):self.frame_const(slot+j,int.from_bytes(data[j:j+8],"little"))
                self.frame_ptr(desc,FP,slot)
            elif isinstance(seed,ast.Call) and isinstance(seed.func,ast.Name) and seed.func.id=="le64":
                check(self.typed_integers and len(seed.args)==1,"expected le64(field)")
                field=seed.args[0]
                check((isinstance(field,ast.Name) and field.id in self.p.inputs and self.p.inputs[field.id][1]=="u64") or (isinstance(field,ast.Attribute) and self.field(field)[2]=="u64"),"expected u64 seed")
                size=8
                # A checked u64 input is already eight immutable LE bytes.
                # Seed slices have byte alignment. Mutable fields still need
                # a snapshot for later signers, even in a readonly expression.
                if (self.wire_seeds and isinstance(field, ast.Name) and not self.fixed
                        and not self.counted_input and field.id not in self.locals
                        and field.id not in self.pinned and self.p.inputs[field.id][0] <= 32760):
                    self.load(2, FP, self.in_data)
                    offset = self.p.inputs[field.id][0]
                    if offset:
                        self.alu("+", 2, offset)
                    self.store(FP, desc, 2)
                else:
                    self.value(field)
                    slot=self.reserve(size)
                    self.store(FP,slot,2)
                    self.frame_ptr(desc,FP,slot)
            else:
                ref = self.key(seed, 5)
                check(ref is not None, "PDA seed must be a string or pubkey")
                # Copy writable data so later writes cannot change signer seeds.
                if self.indexed_key(seed) or (isinstance(seed, ast.Attribute) and seed.attr != "key"):
                    slot = self.reserve(32)
                    for j in range(0, 32, 8):
                        self.load(2, ref[0], ref[1] + j)
                        self.store(FP, slot + j, 2)
                    ref = (FP, slot)
                self.frame_ptr(desc, *ref)
                size = 32
            self.frame_const(desc + 8, size)
        if signing_only:
            # The fixed call has a single signer. Require the runtime to
            # supply its privilege through this exact seed list.
            check(explicit and other is None and not member, "expected local signing seeds")
            self.load(2, self.base(a), 1, 1)
            self.check("!=", 2, 0, 10)
            self.value(explicit)
            self.store(FP, bump, 2, 1)
            return descriptors, len(seeds) + 1, bump
        temp = self.frame
        found = self.reserve(32)
        if fast or inline:
            # The final two slices participate only in the address hash.
            # The signed CPI descriptor count still stops after the bump.
            tail=descriptors+16*len(seeds)
            marker=b"ProgramDerivedAddress"
            slot=self.reserve(24)
            for j in range(0,len(marker),8):
                self.frame_const(slot+j,int.from_bytes(marker[j:j+8],"little"))
            if not inline:
                self.frame_ptr(tail,FP,bump)
            self.frame_const(tail+8,1)
            self.ready_descriptors.add(descriptors)
            self.load(2,FP,self.pid)
            self.store(FP,tail+16,2)
            self.frame_const(tail+24,32)
            if not inline:
                self.frame_ptr(tail+32,FP,slot)
            self.frame_const(tail+40,len(marker))
        if fast:
            # Try high bumps in descending order, then canonical search.
            done=self.label()
            # Keep two likely hits straight-line, then continue with a
            # bounded byte counter rather than restarting the search.
            retry=self.label()
            for candidate in (255,254,253):
                self.frame_const(bump,candidate)
                if candidate==253:self.mark(retry)
                self.pointer(1,FP,descriptors)
                self.const(2,len(seeds)+3)
                self.pointer(3,FP,found)
                self.syscall(SHA256)
                self.check("!=",0,0,10)
                self.const(1,0)
                self.pointer(2,FP,found)
                self.pointer(3,FP,bump+1)
                self.syscall(CURVE_POINT)
                self.branch("==",0,1,done)
                self.check("!=",0,0,10)
            self.load(2,FP,bump,1)
            self.alu("-",2,1)
            self.store(FP,bump,2,1)
            self.repeat_bounds[len(self.insns)]=252
            self.branch("!=",2,0,retry)
        if explicit:
            self.value(explicit)
            self.store(FP,bump,2,1)
            if not inline:
                self.frame_ptr(descriptors+len(seeds)*16,FP,bump)
                self.frame_const(descriptors+len(seeds)*16+8,1)
            # This frame is retained for the signer. Its last descriptor
            # already points at the checked snapshot, even after data writes.
            if other is None and not member and not signing_only:
                self.ready_descriptors.add(descriptors)
        if inline:
            # All three addresses are in this frame. Materialize them after
            # evaluating the bump, with no intervening expression or call.
            # Each store snapshots the current address before r1 advances.
            self.pointer(1, FP, bump)
            self.store(FP, tail, 1)
            self.alu("+", 1, slot - bump)
            self.store(FP, tail + 32, 1)
            self.alu("+", 1, descriptors - slot)
        else:
            self.pointer(1, FP, descriptors)
        seed_error = self.abi_errors.get("seeds." + name, 10)
        if inline:
            # Require a successful digest and exactly the runtime's off-curve
            # result. Do not compare keys or invoke the callee on failure.
            self.const(2, len(seeds) + 3)
            self.pointer(3, FP, found)
            self.syscall(SHA256)
            self.check("!=", 0, 0, seed_error)
            self.const(1, 0)
            self.pointer(2, FP, found)
            self.pointer(3, FP, bump + 1)
            self.syscall(CURVE_POINT)
            self.check("!=", 0, 1, seed_error)
        else:
            self.const(2, len(seeds)+int(explicit is not None))
            if other is None:self.load(3, FP, self.pid)
            else:self.pointer(3,FP,other)
            self.pointer(4, FP, found)
            if explicit:
                if not self.optimize:
                    self.pointer(5, FP, bump)
                self.emit(0x85, imm=0x9377323c, text="call sol_create_program_address")
            else:
                self.pointer(5, FP, bump)
                self.syscall(FIND_PDA)
            self.check("!=", 0, 0, seed_error)
        if fast:self.mark(done)
        self.compare_keys((self.base(a), a.lookup(member)[0] if member else 8), (FP, found), self.error(self.abi_errors.get("pda."+name, self.abi_errors.get("pda."+a.name,10))))
        self.frame = temp

    def validate_pdas(self, target=None):
        for line, name, seeds in self.p.pdas:
            if name in self.p.group or (name in self.ordered_pdas if target is None else name != target):
                continue
            self.sections.append((f"line {line} PDA", len(self.insns)))
            self.derive(name, seeds)

    def reduce_remainder(self, node):
        """A bounded unsigned input below a positive literal is its own remainder."""
        if (self.modern and isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod)
                and isinstance(node.left, ast.Name) and node.left.id in self.p.inputs
                and isinstance(node.right, ast.Constant) and type(node.right.value) is int
                and 0 < node.right.value < 2**64):
            interval = self.facts.get(node.left.id)
            if interval and interval[1] < node.right.value:
                return node.left
        return node

    def literal_word(self, op, n):
        """The left operand has already been evaluated into r2."""
        check(type(n) is int and 0 <= n <= opt.MAX, "constant outside u64")
        if (not n and op in ("+", "-")) or (n == 1 and op in ("*", "/")):
            return True
        if op == "*" and not n:
            self.const(2, 0)
            return True
        if op in ("/", "%") and not n:
            return False  # retain the original division-by-zero failure
        if op == "*":
            maximum = opt.MAX // n
            if maximum < 1 << 31:
                self.check(">", 2, maximum, 11)
            else:
                self.const(3, maximum)
                self.check(">", 2, 3, 11, reg=True)
        register = n >= 1 << 31
        if register:
            self.const(3, n)
        arg = 3 if register else n
        if op == "-":
            self.check("<", 2, arg, 11, reg=register)
        self.alu(op, 2, arg, reg=register)
        if op == "+":
            self.check("<", 2, arg, 11, reg=register)
        return True

    def value(self, node, env=None, depth=0):
        """Evaluate an unsigned expression into r2. Temporaries are stack-local."""
        self.visits += 1
        check(depth < 64 and self.visits < 50000, "expression expansion limit")
        env = env or {}
        if not env:
            node = self.reduce_remainder(node)
        if isinstance(node, ProductWord):
            emit_product(self, node)
            return
        if not env and schedule.schedulable(self,node):
            schedule.schedule(self,node,[2,3,4],OPS)
            return
        if isinstance(node, ast.Constant) and type(node.value) is int:
            check(0 <= node.value < 1 << 64, "constant outside u64")
            self.const(2, node.value)
        elif isinstance(node, ast.Name):
            if node.id in env:
                self.load(2, FP, env[node.id])
            elif node.id in self.pinned:
                self.mov(2,self.pinned[node.id])
            elif node.id in self.locals:
                self.load(2, FP, self.locals[node.id][0])
            else:
                check(node.id in self.p.inputs, f"unknown variable '{node.id}'")
                off, kind = self.p.inputs[node.id]
                check(kind != "pubkey", "expected integer, got pubkey")
                if not self.reg_input:
                    self.load(5, FP, self.in_data)
                self.load_input(2, 1 if self.fixed else (0 if self.reg_input else 5), off+(self.fixed or 0), SIZES[kind])
        elif isinstance(node, ast.Attribute):
            a, off, kind = self.field(node)
            check(kind != "pubkey", "expected integer, got pubkey")
            self.load_input(2, *self.relative_base(a,off), SIZES[kind])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id
            if self.typed_integers and name == "rent_minimum":
                from .fresh import dynamic_minimum
                check(not self.fixed and not node.keywords and len(node.args) == 1 and not env,
                      "expected entry rent_minimum(space:u64)")
                self.value(node.args[0], env, depth+1)
                dynamic_minimum(self)
                return
            if self.typed_integers and name == "key_word":
                check(not node.keywords and len(node.args) == 2 and isinstance(node.args[0], ast.Name)
                      and isinstance(node.args[1], ast.Constant) and type(node.args[1].value) is int
                      and 0 <= node.args[1].value < 4, "invalid key word")
                role = self.account(node.args[0].id)
                self.load_input(2, *self.relative_base(role, 8 + 8 * node.args[1].value))
                return
            if self.typed_integers and name in ("wire_len", "wire8", "wire64"):
                check(not self.fixed and not node.keywords and len(node.args) == int(name != "wire_len"),
                      "invalid instruction read")
                if node.args:
                    self.value(node.args[0], env, depth+1)
                self.load(4, FP, self.in_data)
                if name == "wire_len":
                    self.load_input(2, 4, -8)
                    return
                width = 1 if name == "wire8" else 8
                site = self.wire_sites.get(self.body_index) if self.wire_sites else None
                if (site and site[0] is node and self.in_group and len(self.loops) == 1
                        and not self.blocks and site[4] == width):
                    self.wire_proofs.append(dict(loop=site[1], statement=self.body_index,
                                                 stride=self.wire_stride, header=self.p.input_size,
                                                 scale=site[2], offset=site[3], width=width))
                else:
                    bad = self.abi_errors.get("instruction", 8)
                    self.load_input(3, 4, -8)
                    self.check("<", 3, width, bad)
                    self.alu("-", 3, width)
                    self.check(">", 2, 3, bad, reg=True)
                self.alu("+", 4, 2, reg=True)
                self.load_input(2, 4, 0, width)
                return
            if self.typed_integers and name=="key_matches":
                check(len(node.args)==3 and not node.keywords and isinstance(node.args[0],ast.Name) and isinstance(node.args[2],ast.Name),"invalid data key comparison")
                self.value(node.args[1],env,depth+1)
                self.mov(4,self.base(self.account(node.args[0].id)))
                self.load(3,4,80)
                self.check("<",3,32,13)
                self.alu("-",3,32)
                self.check(">",2,3,13,reg=True)
                self.alu("+",4,2,reg=True)
                miss,done=self.label(),self.label()
                self.compare_keys((4,88),(self.base(self.account(node.args[2].id)),8),miss)
                self.const(2,1)
                self.jump(done)
                self.mark(miss)
                self.const(2,0)
                self.mark(done)
                return
            if self.typed_integers and name in ("clock_slot", "clock_unix_timestamp"):
                check(not node.args and not node.keywords and self.clock is not None,"invalid clock read")
                # The Solana Clock holds five consecutive 64-bit fields.
                self.load(2, FP, self.clock + (32 if name == "clock_unix_timestamp" else 0))
                return
            if self.typed_integers and name=="is_zero":
                check(not node.keywords and len(node.args)==3 and isinstance(node.args[0],ast.Name),"invalid account range")
                span=node.args[2]
                check(isinstance(span,ast.Constant) and type(span.value) is int and 1<=span.value<=256,"invalid scan size")
                size=span.value
                a=self.account(node.args[0].id)
                self.value(node.args[1],env,depth+1)
                self.mov(4,self.base(a))
                self.load(3,4,80)
                self.check("<",3,size,13)
                self.alu("-",3,size)
                self.check(">",2,3,13,reg=True)
                self.alu("+",4,2,reg=True)
                done=self.label()
                self.const(2,0)
                off=0
                for width in (8,4,2,1):
                    while off+width<=size:
                        self.load(3,4,88+off,width)
                        self.branch("!=",3,0,done)
                        off+=width
                self.const(2,1)
                self.mark(done)
                return
            if self.typed_integers and name=="data_len":
                check(not node.keywords and len(node.args)==1 and isinstance(node.args[0],ast.Name),"expected data_len(account)")
                self.load_input(2,self.base(self.account(node.args[0].id)),80)
                return
            if self.typed_integers and name in {"load8","load16","load32","load64","key_at","owned_by_key"}:
                check(not node.keywords and len(node.args)==(3 if name=="key_at" else 2) and isinstance(node.args[0],ast.Name),"invalid account read")
                a=self.account(node.args[0].id)
                if name=="owned_by_key":
                    status = self.abi_errors.get("owner." + a.name, 4 << 32)
                    self.key_constant(self.base(a),40,address(ast.literal_eval(node.args[1])),status)
                    self.const(2,1)
                    return
                size={"load8":1,"load16":2,"load32":4,"load64":8,"key_at":32}[name]
                # The prologue established the prefix, including any growth.
                # Never let a physical displacement overflow signed i16.
                index = node.args[1]
                access = self.record_accesses.get(getattr(self, "body_index", None)) if not env else None
                if access and size <= 8:
                    from .selected import read
                    read(self, access, a, size)
                    return
                if (size <= 8 and a.minimum and isinstance(index, ast.Constant)
                        and type(index.value) is int and 0 <= index.value <= a.minimum - size
                        and index.value + 88 <= 32767):
                    self.load_input(2, self.base(a), index.value + 88, size)
                    return
                self.value(node.args[1],env,depth+1)
                self.mov(4,self.base(a))
                self.load_input(3,4,80)
                self.check("<",3,size,13)
                self.alu("-",3,size)
                self.check(">",2,3,13,reg=True)
                self.alu("+",4,2,reg=True)
                if size==32:
                    check(isinstance(node.args[2],ast.Name),"expected account")
                    self.compare_keys((4,88),(self.base(self.account(node.args[2].id)),8),self.error(4<<32))
                    self.const(2,1)
                else:self.load_input(2,4,88,size)
                return
            if self.typed_integers and name=="group_count":
                check(self.p.group and not node.args and not node.keywords,"expected grouped accounts")
                self.load(2,FP,self.extra)
                return
            if self.typed_integers and name=="bump_of":
                check(len(node.args)==1 and isinstance(node.args[0],ast.Name) and node.args[0].id in self.signed,"expected local PDA")
                self.load(2,FP,self.signed[node.args[0].id][2],1)
                return
            if name==INDEXED_ACCESS:
                off,width=self.indexed_address(node,False,env,depth)
                self.load(2,4,off,width)
                return
            if name not in self.p.functions and name in ("muldiv","muldiv_up","muldiv_strict","pow_scaled"):
                from .ratio import invoke
                invoke(self,node,env,depth)
                return
            if name in ("__rb17quot","__rb17remlo","__rb17remhi"):
                from .division import emit
                emit(self,node,env,depth)
                return
            if name.removesuffix("_compat") in ("has_extension","extension_u8","extension_u16","extension_u64"):
                tlv.emit(self,node)
                return
            check(not (self.typed_integers and name.startswith("__rbi_wide_")), "expected wide call statement")
            check(name in self.p.functions, f"unknown function '{name}'")
            params, body = self.p.functions[name]
            check(not node.keywords and len(params) == len(node.args), f"wrong argument count for {name}")
            if self.typed_integers and name.startswith("__rbi_leaf_"):
                from .leaf import invoke
                invoke(self,name,node,params,body,env,depth)
                return
            # Substitute only when parameters are evaluated once in source order.
            if (self.optimize and isinstance(body, ast.BinOp)
                    and isinstance(body.left, ast.Name) and isinstance(body.right, ast.Name)
                    and [body.left.id, body.right.id] == params):
                self.value(ast.BinOp(node.args[0], body.op, node.args[1]), env, depth+1)
                return
            saved, args = self.frame, {}
            for param, arg in zip(params, node.args):
                self.value(arg, env, depth+1)
                args[param] = self.reserve(8)
                self.store(FP, args[param], 2)
            self.value(body, args, depth+1)
            self.frame = saved
        elif isinstance(node, ast.BinOp) and type(node.op) in OPS:
            op = OPS[type(node.op)]
            saved = self.frame
            self.value(node.left, env, depth+1)
            compact = self.compact_math and self.typed_integers
            proved = self.intervals is not None and not env and self.intervals.safe(node)
            if self.path is not None and not env and node in self.path.safe:
                proved = True
            if not proved and self.field_facts is not None and self.intervals is not None and not env:
                proved = self.field_facts.bounds(node, self.intervals.ranges) is not None
            if not proved and self.relational is not None and not env:
                proved = self.relational.safe(node)
            if env and self.native_env is not None and env is self.native_env[0]:
                proved = self.native_facts.infer(node, self.native_env[1], orders=self.field_ranges).total
            if compact and not proved and isinstance(node.right, ast.Constant) and self.literal_word(op, node.right.value):
                return
            # Keep the left operand's evaluation and all of its checked failures.
            if ((self.modern or self.slot_reuse or proved) and isinstance(node.right, ast.Constant)
                    and type(node.right.value) is int
                    and ((node.right.value == 0 and op in ('+', '-', '|', '^'))
                         or (node.right.value == 1 and op in ('*', '/')))):
                return
            if (self.slot_reuse and op in ("/", "%") and isinstance(node.right, ast.Constant)
                    and type(node.right.value) is int and 0 < node.right.value < 2**31):
                self.alu(op, 2, node.right.value)
                return
            safe = self.modern and not env and opt.bounds(node,self.facts) is not None
            if compact and op in ("*", "+"):
                left, right = _word_bound(node.left), _word_bound(node.right)
                safe = (left * right if op == "*" else left + right) <= opt.MAX
            safe = safe or proved
            if safe and isinstance(node.right,ast.Constant) and 0<=node.right.value<2**31:
                self.alu(op,2,node.right.value)
                return
            if self.modern and ast.dump(node.left)==ast.dump(node.right):
                self.mov(3,2)
            elif self.optimize and isinstance(node.right, (ast.Name, ast.Attribute)):
                # A leaf is a single load, possibly preceded by a base load in r5.
                self.value(node.right, env, depth+1)
                opcode, _, src, off, imm, text = self.insns.pop()
                self.emit(opcode, 3, src, off, imm, text.replace(" r2,", " r3,"))
            elif self.optimize and isinstance(node.right, ast.Constant) and type(node.right.value) is int:
                self.const(3, node.right.value)
            else:
                scratch = self.reserve(8)
                self.store(FP, scratch, 2)
                self.value(node.right, env, depth+1)
                self.mov(3, 2)
                self.load(2, FP, scratch)
            self.frame = saved
            if safe:
                self.alu(op,2,3,reg=True)
                return
            if op == "-":
                self.check("<", 2, 3, 11, reg=True)
            elif op in ("/", "%"):
                self.check("==", 3, 0, 11)
            elif op == "*":
                ok = self.label()
                self.branch("==", 3, 0, ok)
                if self.fixed and 4 in self.pinned.values():
                    spill=self.reserve(8)
                    self.store(FP,spill,4)
                self.const(4, -1)
                self.alu("/", 4, 3, reg=True)
                self.check(">", 2, 4, 11, reg=True)
                if self.fixed and 4 in self.pinned.values():
                    self.load(4,FP,spill)
                    self.frame=saved
                self.mark(ok)
            self.alu(op, 2, 3, reg=True)
            if op == "+":
                self.check("<", 2, 3, 11, reg=True)
        else:
            raise ValueError("expected an unsigned expression")

    def condition(self, node, fail):
        check(isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in FALSE,
              "expected a single comparison")
        op = FALSE[type(node.ops[0])]
        left, right = node.left, node.comparators[0]
        first = self.key(left, 4)
        # A second indexed operand may itself need scratch registers.
        if first and first[0] == 4 and self.indexed_key(right):
            saved = self.frame
            slot = self.reserve(8)
            self.store(FP, slot, 4)
            second = self.key(right, 5)
            self.load(4, FP, slot)
            self.frame = saved
        else:
            second = self.key(right, 5)
        if first or second:
            check(first and second and op in ("==", "!="), "compare two pubkeys with == or !=")
            self.compare_keys(first, second, fail, equal=op == "!=")
            return
        # Checked addition either traps or is at least either unsigned operand.
        if (self.modern and isinstance(node.ops[0],ast.GtE) and isinstance(left,ast.BinOp)
                and isinstance(left.op,ast.Add) and isinstance(right,ast.Name)
                and any(ast.dump(right)==ast.dump(x) for x in (left.left,left.right))):
            self.value(left)
            return
        lr=schedule.register(self,left) if self.fixed else None
        rr=schedule.register(self,right) if self.fixed else None
        if lr is None:
            start=len(self.insns)
            self.value(left)
            # A conditional jump leaves the compared value live on fallthrough.
            if self.modern and not self.fixed and start>=2 and len(self.insns)==start+1:
                from .sbpf import LOAD,JUMPS
                prev,branch,current=self.insns[-3:]
                if (current==prev and current[0] in LOAD.values() and current[1]!=current[2]
                    and branch[0] in JUMPS.values() and branch[1]==2
                    and not {start-1,start}.intersection(self.labels.values())):
                    self.insns.pop()
            lr=2
        if rr is not None:
            self.branch(op,lr,rr,fail,reg=True)
            return
        if isinstance(right, ast.Constant) and type(right.value) is int and 0 <= right.value < 1 << 31:
            self.branch(op, lr, right.value, fail)
        elif (self.intervals is not None and not self.fixed and isinstance(right, ast.Constant)
              and type(right.value) is int and 0 <= right.value < 1 << 64):
            self.const(3, right.value)
            self.branch(op, lr, 3, fail, reg=True)
        elif (self.fixed and self.late and schedule.schedulable(self,right)
              and lr!=3 and schedule.cost(right)<=2 and 4 not in self.pinned.values()):
            schedule.schedule(self,right,[3,4],OPS)
            self.branch(op,lr,3,fail,reg=True)
        elif (self.indexed and self.optimize and self.p.binary_ir and not self.typed_integers
              and isinstance(right, ast.Attribute)):
            # A plain data field cannot call or overwrite the left operand.
            account, offset, kind = self.field(right)
            check(kind != "pubkey", "expected integer, got pubkey")
            self.load(3, self.base(account), offset, SIZES[kind])
            self.branch(op, lr, 3, fail, reg=True)
        elif (not self.fixed and isinstance(right, ast.Name)
              and (self.modern or (self.intervals is not None and right.id in self.p.inputs))):
            # A scalar input only loads the word, possibly via a pointer
            # reload in r5. Keep locals visible to spill allocation.
            self.value(right)
            opcode,_,src,off,imm,text=self.insns.pop()
            self.emit(opcode,3,src,off,imm,text.replace(" r2,", " r3,"))
            self.branch(op,lr,3,fail,reg=True)
        else:
            slot = self.reserve(8)
            self.store(FP, slot, lr)
            self.value(right)
            self.load(3, FP, slot)
            self.frame -= 8
            self.branch(op, 3, 2, fail, reg=True)


    def hash_fields(self, node, destination):
        """Pack fixed-width values in wire order and call the VM Keccak syscall."""
        check(self.typed_integers and len(node.args)==1 and not node.keywords
              and isinstance(node.args[0],ast.List) and 1 <= len(node.args[0].elts) <= 16,
              "invalid digest payload")
        saved = self.frame
        data = self.reserve(32*len(node.args[0].elts))
        size = 0
        for item in node.args[0].elts:
            check(isinstance(item,ast.Call) and len(item.args)==1 and not item.keywords
                  and ast.unparse(item.func) in ("u8","u64","pubkey"),"invalid digest field")
            width = SIZES[ast.unparse(item.func)]
            if width == 32:
                ref = self.key(item.args[0],5)
                check(ref,"expected digest key")
                for j in range(0,32,8):
                    self.load(2,ref[0],ref[1]+j)
                    self.store(FP,data+size+j,2)
            else:
                self.value(item.args[0])
                if width==1:self.check(">",2,255,11)
                self.store(FP,data+size,2,width)
            size += width
        span = self.reserve(16)
        self.frame_ptr(span,FP,data)
        self.frame_const(span+8,size)
        self.pointer(1,FP,span)
        self.const(2,1)
        self.pointer(3,FP,destination)
        self.emit(0x85,imm=0xd7793abb,text="call sol_keccak256")
        self.check("!=",0,0,13)
        if self.reg_input:self.load(0,FP,self.in_data)
        self.frame = saved

    def invoke(self, node):
        """Build SolInstruction, SolAccountMeta and SolAccountInfo on the VM stack."""
        check(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == "invoke" and len(node.args) == 3 and not node.keywords,
              "expected invoke(target, [permissions], [data])")
        target, args, data = node.args
        from . import owner_call
        bound = owner_call.binding(target, args)
        check(isinstance(args, ast.List) and isinstance(data, ast.List), "expected a target and two lists")
        if bound:
            callee, writer = owner_call.prepare(self, bound)
        else:
            callee = self.account(target.id)
            check(callee.target is not None or "token_interface" in callee.flags, "CPI requires a pinned callee")
        from . import token_setup
        retirement = token_setup.retiring(self, node) if self.typed_integers and not bound else None
        saved = self.frame
        metas, used, signers = [], {}, []
        limit=0
        authority=None
        for entry in args.elts:
            mode, name, local_seeds = cpi_role(entry)
            if mode in {"signers","read_all","write_all"}:
                check(self.p.remaining and self.p.remaining[2]=={"signers":"signers","read_all":"readonly","write_all":"writable"}[mode],"tail permission mismatch")
                check(self.p.remaining and entry is args.elts[-1] and entry.args[0].id==self.p.remaining[0],"expected final declared signer list")
                limit=self.p.remaining[1]
                self.tail_used=True
                continue
            if mode=="authority":
                check(self.p.remaining and self.p.remaining[2]=="signers" and authority is None,"expected single conditional authority")
                authority=len(metas)
            a = self.account(name)
            check("fresh" not in a.flags or a.name in self.created or a.size is None,"create PDA before passing to CPI")
            check(a != callee, "duplicate CPI account or target")
            register_role(used, a.name, mode, self.typed_integers and
                          (a.name in self.signed or local_seeds is not None))
            writable = mode in ("write", "write_sign")
            signer = mode in ("sign", "write_sign", "sign_again", "sign_with")
            check(not writable or "mut" in a.flags, f"cannot forward {a.name} as writable")
            if local_seeds:
                check(not a.alias and a.name not in self.p.group and not a.flags & {"signer", "fresh"}
                      and all(key != a.name for _, key, _ in self.p.pdas),
                      "sign_with requires a plain non-signer account")
                signers.append(self.derive(a.name, local_seeds, signing_only=True))
            elif signer and a.name in self.signed:
                signers.append(self.signed[a.name])
            elif signer:
                check("signer" in a.flags, f"{a.name} has no signer privilege or PDA")
            metas.append((a, writable, signer))
        check(authority is None or limit,"authority requires signer list")
        check_signers(used, limit)
        check(len(signers) <= 16, "too many PDA signers")
        payload = []
        prefix = None
        for arg in data.elts:
            if isinstance(arg, ast.Call) and ast.unparse(arg.func) == "keccak256":
                check(not bound, "hash fields require a fixed CPI target")
                payload.append((32, arg))
                continue
            prefix = owner_call.prefix_words(arg)
            if prefix:
                check(bound and arg is data.elts[-1], "expected trailing prefix_words on owner invocation")
                payload.extend((8, word) for word in prefix[1:])
                continue
            check(isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name)
                  and arg.func.id in SIZES and arg.func.id != "u32" and len(arg.args) == 1 and not arg.keywords,
                  "encode data with u8, u64 or pubkey")
            payload.append((SIZES[arg.func.id], arg.args[0]))

        ix = self.reserve(40)
        meta = self.reserve(max(1, len(metas)+limit) * 16)
        infos = self.reserve(max(1, len(used)+limit) * 56)
        size = sum(width for width, _ in payload)
        raw = self.reserve(max(1, size))
        seeds = self.reserve(max(1, len(signers)) * 16)
        # Adjacent classic transfers share the immutable instruction header,
        # metadata flags and fixed token lengths. Rebuild all account pointers.
        reuse = self.modern and not self.typed_integers and self.payment_pending and self.classic_payment(node)
        layout, retain, copies = None, False, {}
        if self.compact_cpi and self.optimize and self.typed_integers:
            from . import cpi_frame
            copies = cpi_frame.key_copies(payload, raw)
            if (not bound and not signers and not self.p.remaining and not self.ata_calls
                    and not self.loops and self.p.body[self.body_index][1][0] == "invoke"
                    and callee.target is not None and not callee.alias and not prefix
                    and len(used) == len(metas) and not any(a.alias for a, _, _ in metas)):
                layout = cpi_frame.signature(callee, metas, ix, meta, infos)
                retain = cpi_frame.adjacent(self, layout)
        transfer_layout, kept = None, ()
        if (self.cpi_slots and not bound and not self.p.remaining and not self.ata_calls
                and not self.loops and not self.blocks and not self.token_creation and not prefix
                and self.p.body[self.body_index][1][0] == "invoke"
                and callee.target == address(SPL) and not callee.alias
                and len(used) == len(metas) and not any(a.alias for a, _, _ in metas)):
            from . import cpi_frame
            transfer_layout = cpi_frame.signature(callee, metas, ix, meta, infos)
            kept = cpi_frame.retained_roles(self, transfer_layout)
        emitted = set()
        for i, (a, writable, signer) in enumerate(metas):
            if i in kept and a.size is not None:
                emitted.add(a.name)
                continue
            if retain:
                # Pointers still reference the live accounts. Length is a value.
                if a.size is None:
                    base, delta = self.relative_base(a, 0)
                    self.load(3, base, delta+80)
                    self.store(FP, infos+56*i+16, 3)
                continue
            base,delta = self.relative_base(a,0)
            m, info = meta + 16*i, infos + 56*len(emitted)
            self.pointer(2, base, delta+8)
            self.store(FP, m, 2)
            # Preserve every ordered meta, with one account info per outer account.
            if a.name in emitted:
                self.frame_const(m+8, int(writable) + (int(signer) << 8))
                continue
            emitted.add(a.name)
            self.store(FP, info, 2)
            if not reuse:self.frame_const(m+8, int(writable) + (int(signer) << 8))
            if self.optimize:
                # r2 already points at the key, 64 bytes before lamports.
                self.alu("+", 2, 64)
                self.store(FP, info+8, 2)
            else:
                self.frame_ptr(info+8, base, 72)
            if self.optimize and a.size is not None:
                if not reuse or i==2:self.frame_const(info+16, a.size)
            else:
                self.load(3, base, delta+80)
                self.store(FP, info+16, 3)
            # The immediate length store preserved the lamports pointer.
            if self.optimize and (a.size is None or 0 <= a.size < 2**31):
                self.alu("+",2,16)
                self.store(FP,info+24,2)
            else:
                self.frame_ptr(info+24, base, 88)
            if self.optimize:
                self.alu("-", 2, 48)
                self.store(FP, info+32, 2)
            else:
                self.frame_ptr(info+32, base, 40)
            if not reuse:self.frame_const(info+40, -1)     # unused rent epoch
            self.load(2, base, delta+1, 4)
            if self.modern and self.late:
                # The fourth byte and the remaining tail are C ABI padding.
                self.store(FP, info+48, 2, 4)
            else:
                self.alu("&", 2, 0xffffff)
                self.store(FP, info+48, 2)
        if limit:
            if authority is not None:
                multi=self.label()
                self.load(2,FP,self.extra)
                self.branch("!=",2,0,multi)
                self.load(2,self.base(metas[authority][0]),1,1)
                self.check("!=",2,1,3)
                self.frame_const(meta+authority*16+8,256)
                self.mark(multi)
            interfaces.forward(self,len(metas),limit,meta,infos)
        off = raw
        for width, expr in payload:
            if reuse and width==1:
                # Both legs are pinned classic transfers with the same tag.
                off += 1
                continue
            if (self.optimize and width == 1 and isinstance(expr, ast.Constant)
                    and type(expr.value) is int and 0 <= expr.value <= 255):
                self.emit(0x72, FP, off=off, imm=expr.value, text=f"st8 [r10{off:+d}], {expr.value}")
            elif width == 32 and isinstance(expr, ast.Call) and ast.unparse(expr.func) == "keccak256":
                self.hash_fields(expr, off)
            elif width == 32:
                if off in copies and copies[off] is None:
                    off += width
                    continue
                if (isinstance(expr,ast.Call) and isinstance(expr.func,ast.Name)
                        and expr.func.id=="program_id" and not expr.args and not expr.keywords):
                    self.load(5,FP,self.pid)
                    ref=(5,0)
                else:ref = self.key(expr, 5)
                check(ref, "expected pubkey in CPI")
                for word in range(0, 32, 8):
                    self.load(2, ref[0], ref[1]+word)
                    self.store(FP, off+word, 2)
                    for dest in copies.get(off, ()):
                        self.store(FP, dest+word, 2)
            else:
                self.value(expr)
                if width == 1:
                    self.check(">", 2, 255, 11)
                self.store(FP, off, 2, width)
            off += width
        for i, (descriptor, count, bump) in enumerate(signers):
            bump_ptr = False
            if not self.late or descriptor not in self.ready_descriptors:
                self.frame_ptr(descriptor + (count-1)*16, FP, bump)
                self.frame_const(descriptor + (count-1)*16 + 8, 1)
                # The immediate length store leaves r2 at the bump byte.
                bump_ptr = self.cpi_slots and self.optimize
            if bump_ptr:
                self.alu("+", 2, descriptor - bump)
                self.store(FP, seeds+16*i, 2)
            else:
                self.frame_ptr(seeds+16*i, FP, descriptor)
            self.frame_const(seeds+16*i+8, count)
        if retain:
            # The new data slice may have a different width and frame address.
            self.frame_ptr(ix+24, FP, raw)
            self.frame_const(ix+32, size)
        elif not reuse:
            self.frame_ptr(ix, *self.relative_base(callee,8))
            self.frame_ptr(ix+8, FP, meta)
            if limit:
                self.load(3,FP,self.extra)
                self.alu("+",3,len(metas))
                self.store(FP,ix+16,3)
            else:self.frame_const(ix+16, len(metas))
            if self.optimize:
                self.alu("+",2,raw-meta)
                self.store(FP,ix+24,2)
            else:
                self.frame_ptr(ix+24, FP, raw)
            if prefix:
                capacity = len(prefix) - 1
                self.value(prefix[0])
                self.check(">", 2, capacity, 3 << 32)
                self.alu("*", 2, 8)
                self.alu("+", 2, size - capacity*8)
                self.store(FP, ix+32, 2)
            else:
                self.frame_const(ix+32, size)
        self.pointer(1, FP, ix)
        if self.optimize and not reuse and not prefix:
            self.alu("+",2,infos-raw)
        elif self.late and reuse and signers:
            # Last seed descriptor address remains live in r2.
            self.alu("+",2,infos-signers[-1][0])
        else:
            self.pointer(2, FP, infos)
        if limit:self.load(3,FP,ix+16)
        else:self.const(3, len(used))
        if self.modern and self.late and not signers:
            self.mov(4,2)  # aligned, valid stack address for an empty slice
        else:
            self.pointer(4, FP, seeds)
        self.const(5, len(signers))
        self.syscall(INVOKE)
        self.check("!=", 0, 0, 12)
        if layout and self.next_transfer:
            self._cpi_frame = (self.body_index, layout, len(self.insns))
        if transfer_layout and self.next_transfer and self.classic_payment(node):
            self._transfer_frame = (self.body_index, transfer_layout, len(self.insns))
        if bound:
            owner_call.resume(self, callee, writer, infos)
        elif retirement is not None:
            token_setup.resume_retirement(self, retirement, infos)
        elif self.typed_integers and self.next_transfer:
            from .ata import resume
            self.ata_calls = resume(self, node, infos)
            if token_setup.resume_allocation(self, node, infos):
                self._token_allocation = self.body_index, node
        self.frame = saved
        return bool(bound)

    def indexed_span(self, node, write=False, *, key=False):
        # The IR must identify a contiguous typed span inside one declared
        # record. Recheck the physical bound even when source guards exist.
        check(len(node.args)==3 and not node.keywords, "expected array span and index")
        first, capacity, pos = node.args
        check(isinstance(capacity,ast.Constant) and type(capacity.value) is int
              and 1 <= capacity.value <= 1024, "invalid array capacity")
        count=capacity.value
        if isinstance(first,ast.Name):
            check(not write, "cannot write input array")
            account=None
            fields,name=self.p.inputs,first.id
        else:
            account,_,_=self.field(first)
            check(not write or {"mut","owned"} <= account.flags or account.name in self.created,
                  "array assignment requires a writable, program-owned account")
            fields,name=account.fields,first.attr
        check(name.endswith("__0") and name in fields, "expected first array element")
        off,kind=fields[name]
        if key:
            check(kind == "pubkey", "expected pubkey array")
        else:
            check(kind in ("u8","u64"), "expected numeric array")
        width=SIZES[kind]
        check(all(fields.get(name[:-1]+str(i))==(off+i*width,kind) for i in range(count)),
              "noncontiguous array span")
        return account, off, width, count, pos

    def indexed_address(self, node, write=False, env=None, depth=0, *, key=False, scratch=4):
        account, off, width, count, pos = self.indexed_span(node, write, key=key)
        self.value(pos,env,depth+1)
        self.check(">=",2,count,13)
        if width!=1:
            self.alu("*",2,width)
        if account is None:
            self.load(scratch,FP,self.in_data)
            if self.counted_input and off + count * width > self.counted_input[1]:
                check(off == self.counted_input[1] and width == 1, "unexpected counted array span")
                # The prologue proved length >= header. Test the index
                # before adding it to the actual instruction pointer.
                self.load(3, 4, -8)
                self.alu("-", 3, off)
                self.check(">=", 2, 3, 13, reg=True)
        else:
            self.mov(scratch,self.base(account, scratch))
        self.alu("+",scratch,2,reg=True)
        return off,width

    def assign(self, target, expr):
        if isinstance(target, ast.Call) and ast.unparse(target.func) in ("__rbi_store64", "__rbi_store8"):
            byte = ast.unparse(target.func) == "__rbi_store8"
            width = 1 if byte else 8
            check(self.typed_integers and len(target.args)==2 and not target.keywords,"invalid region store")
            region = target.args[0]
            fixed_guard = None
            check(not byte or (self.byte_stores and isinstance(region, ast.Attribute)),
                  "byte store requires a fixed record build")
            if isinstance(region, ast.Call):
                check(isinstance(region.func, ast.Name) and region.func.id == "tail"
                      and not region.keywords and len(region.args) == 1
                      and isinstance(region.args[0], ast.Name), "expected tail(account)")
                a = self.account(region.args[0].id)
                check({"owned", "mut"} <= a.flags and a.minimum
                      and a.flags.intersection({"prefix", "grow"}), "invalid writable tail")
                off = 88 + a.minimum
                self.value(target.args[1])
                # Test the unsigned offset before adding it to an account pointer.
                self.load(3, self.base(a), 80)
                self.check("<", 3, a.minimum + 8, 13)
                self.alu("-", 3, a.minimum + 8)
                self.check(">", 2, 3, 13, reg=True)
            else:
                a,off,kind=self.field(region)
                check({"owned","mut"}<=a.flags and kind.startswith("opaque") and int(kind[6:])>=8,"invalid writable region")
                self.value(target.args[1])
                self.check(">", 2, int(kind[6:]) - width, 13)
                fixed = not a.alias and a.size is not None and a.flags <= {"mut", "owned", "signer"}
                check(not byte or fixed, "byte store needs a fixed owned account")
                # The comparison already incorporates the physical store width.
                if self.store_bounds and fixed:
                    fixed_guard = self.insns[-1]
            saved=self.frame
            ptr=self.reserve(8)
            self.mov(4,self.base(a))
            self.alu("+",4,2,reg=True)
            self.store(FP,ptr,4)
            self.value(expr)
            self.load(4,FP,ptr)
            self.store(4, off, 2, width)
            if fixed_guard is not None:
                # Preserve both instruction identities through allocation.
                self.fixed_store_checks.append((fixed_guard, self.insns[-1]))
            self.frame=saved
            return
        if self.indexed_key(target):
            off, _ = self.indexed_address(target, write=True, key=True)
            saved = self.frame
            if self.indexed_key(expr):
                slot = self.reserve(8)
                self.store(FP, slot, 4)
            ref = self.key(expr, 5)
            check(ref, "assignment requires a pubkey")
            if self.indexed_key(expr):
                self.load(4, FP, slot)
                self.frame = saved
            for word in range(0, 32, 8):
                self.load(2, ref[0], ref[1]+word)
                self.store(4, off+word, 2)
            return
        if isinstance(target,ast.Call) and isinstance(target.func,ast.Name) and target.func.id==INDEXED_ACCESS:
            off,width=self.indexed_address(target,True)
            saved=self.frame
            ptr=self.reserve(8)
            self.store(FP,ptr,4)
            self.value(expr)
            if width==1:self.check(">",2,255,11)
            self.load(4,FP,ptr)
            self.store(4,off,2,width)
            self.frame=saved
            return
        if isinstance(target, ast.Name):
            check(target.id in self.locals and self.locals[target.id][1],
                  "assignment requires a mutable var")
            self.value(expr)
            self.store(FP, self.locals[target.id][0], 2)
            return
        a, off, kind = self.field(target)
        check(target.attr in a.fields and ({"mut", "owned"} <= a.flags or a.name in self.created),
              "field assignment requires a writable, program-owned data field")
        if kind == "pubkey":
            from .semantics import zero_key_literal
            if zero_key_literal(expr):
                check(self.typed_integers, "zero_key requires checked integers")
                base = self.base(a)
                self.const(2, 0)
                for word in range(0, 32, 8):
                    self.store(base, off+word, 2)
                return
            ref = self.key(expr, 4)
            check(ref, "assignment requires a pubkey")
            base = self.base(a)
            for word in range(0, 32, 8):
                self.load(2, ref[0], ref[1]+word)
                self.store(base, off+word, 2)
        else:
            if self.fixed and self.late and kind=="u64":
                expr = self.reduce_remainder(expr)
                r=terminal.guarded_sub(self,expr)
                if r is None:r=terminal.emit(self,expr,OPS)
                if r is not None:
                    self.store(*self.relative_base(a,off),r)
                    return
            self.value(expr)
            if kind == "u8":
                self.check(">", 2, 255, 11)
            self.store(self.base(a), off, 2, SIZES[kind])

    def fixed_token_call(self,node):
        creation = getattr(self, "_token_allocation", None)
        if creation and creation == (self.body_index, node):
            return True
        if any(node is call for call in self.ata_calls):
            return True
        # Successful classic SPL Transfer, MintTo and Burn preserve data lengths
        # and account owners. Never chain an unknown program or closure here.
        if self.classic_payment(node):return True
        if not isinstance(node,ast.Call) or len(node.args)!=3:return False
        prog,metas,data=node.args
        if not isinstance(prog,ast.Name):return False
        account=self.account(prog.id)
        if account.target==bytes(32):
            return isinstance(metas,ast.List) and len(metas.elts)==2 and isinstance(data,ast.List) and len(data.elts)==5 and [ast.unparse(x) for x in data.elts[:4]]==["u8(2)","u8(0)","u8(0)","u8(0)"] and isinstance(data.elts[4],ast.Call) and ast.unparse(data.elts[4].func)=="u64"
        target=address(SPL22) if "token_interface" in account.flags else account.target
        if target not in (address(SPL),address(SPL22)):
            return False
        if not isinstance(metas,ast.List) or not isinstance(data,ast.List):return False
        from .token_setup import fixed_token_setup
        if account.target == address(SPL22) and fixed_token_setup(metas.elts, data.elts):
            return True
        if (account.target == address(SPL22) and not self.next_transfer
                and ast.unparse(data) == "[u8(6), u8(0), u8(0)]"
                and len(metas.elts) == 2 and all(isinstance(x, ast.Call)
                    and ast.unparse(x.func) == role for x, role in zip(metas.elts, ("write","sign")))):
            return True
        # CloseAccount changes layout. Only permit the last leg of a chain.
        if (account.target == address(SPL) and not self.next_transfer
                and ast.unparse(data) == "[u8(9)]" and len(metas.elts) == 3
                and all(isinstance(x, ast.Call) and ast.unparse(x.func) == role
                        for x, role in zip(metas.elts, ("write","write","sign")))):
            return True
        if len(data.elts)==3:
            tag,amount,decimals=data.elts
            if ast.unparse(tag)=="u8(15)" and 3<=len(metas.elts)<=14:
                return all(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id==t for n,t in [(amount,"u64"),(decimals,"u8")])
        # Extension-capable transfers are terminal: a hook can change accounts.
        if target==address(SPL22) and (self.next_transfer or len(data.elts)!=3):return False
        if len(metas.elts)==4 and len(data.elts)==3:
            tag,amount,decimals=data.elts
            return ast.unparse(tag)=="u8(12)" and all(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id==t for n,t in [(amount,"u64"),(decimals,"u8")])
        if len(metas.elts)!=3 or len(data.elts)!=2:return False
        tag,amount=data.elts
        return (ast.unparse(tag) in ("u8(7)","u8(8)") and isinstance(amount,ast.Call)
                and isinstance(amount.func,ast.Name) and amount.func.id=="u64")

    def classic_payment(self,node):
        """Only classic SPL Transfer preserves both account layouts across a leg."""
        if not (isinstance(node,ast.Call) and len(node.args)==3):return False
        prog,metas,data=node.args
        if not isinstance(prog,ast.Name) or self.account(prog.id).target!=address(SPL):return False
        if not isinstance(metas,ast.List) or not isinstance(data,ast.List):return False
        if len(metas.elts)!=3 or len(data.elts)!=2:return False
        for i,(item,mode) in enumerate(zip(metas.elts,("write","write","sign"))):
            if not (isinstance(item,ast.Call) and isinstance(item.func,ast.Name) and item.func.id==mode
                    and len(item.args)==1 and isinstance(item.args[0],ast.Name)):return False
            if i<2 and "token" not in self.account(item.args[0].id).flags:return False
        tag,amount=data.elts
        return (ast.dump(tag)==ast.dump(ast.parse("u8(3)",mode="eval").body)
                and isinstance(amount,ast.Call) and isinstance(amount.func,ast.Name) and amount.func.id=="u64")

    def begin_loop(self, words):
        if self.typed_ranges and self.compact_math and self.optimize and self.typed_integers:
            from .scaled_products import sites
            self.scaled_sites.update(sites(self))
        dynamic=len(words)==9
        check(len(words) in (7,9) and words[2:6] == ["in","0",".","."] and
              isinstance(words[-1], str) and words[-1].isascii() and words[-1].isdigit(),
              "expected for i in 0..N or 0..length limit N")
        count = int(words[-1])
        product = count * (self.loops[-1][-1] if self.loops else 1)
        if words[0] == "while":
            check(self.typed_integers and not dynamic and 2 <= count and product < 2**31,
                  "invalid bounded while product")
        else:
            check(1 <= count and product <= 65535, "native loop bound product must be 1..65535")
        check(len(self.loops) < 8, "loop nesting exceeds 8")
        saved = self.frame, self.locals.copy(), self.p.names.copy()
        end=bound=None
        grouped = bool(self.p.group and dynamic and words[6] in self.group_bounds)
        records = grouped and self.p.remaining[2] == "owned_group"
        if dynamic:
            check(words[7]=="limit" and words[6] in self.locals and not self.locals[words[6]][1],
                  "runtime bound requires an immutable snapshot")
            bound=self.extra if records else self.locals[words[6]][0]
            end=self.label()
            self.load(2,FP,bound)
            if records:
                check(count == self.p.remaining[1], "owned group requires declared capacity")
                self.ordered_passes.append(self.body_index)
                groups.wire_prefix(self, words[1])
            else:
                self.check(">",2,count,13)
            self.branch("==",2,0,end)
        if grouped and not records:
            self.load(2,FP,self.extra)
            self.load(3,FP,bound)
            self.check("!=",2,3,1,reg=True)
        name = self.p.declare(words[1])
        if (dynamic and self.optimize and not self.p.group
                and (not self.typed_integers or (self.typed_ranges and count > 1))
                and self.indexed and self.p.binary_ir):
            from .collections import emit_key_scan
            if emit_key_scan(self, name, count, end):
                self.frame, self.locals, self.p.names = saved
                self.scan_skips.update((self.body_index+1, self.body_index+2))
                return
        slot = self.reserve(8)
        self.locals[name] = (slot, False)
        self.const(2, 0)
        self.store(FP, slot, 2)
        start = self.label()
        self.mark(start)
        self.loops.append((start, slot, count, saved, end, bound, len(self.blocks), product))
        if grouped:groups.begin(self)

    def loop_exit(self):
        # Dynamic loops already have a zero-trip exit. Fixed loops need
        # one only when a break or a proven permanent miss targets it.
        start, slot, count, saved, end, bound, depth, product = self.loops[-1]
        if end is None:
            end = self.label()
            self.loops[-1] = (start, slot, count, saved, end, bound, depth, product)
        return end

    def end_loop(self):
        check(self.loops, "unexpected done")
        start, slot, count, saved, end, bound, depth, _ = self.loops.pop()
        check(len(self.blocks) == depth, "branch crosses loop boundary")
        # The private immutable index starts at zero. Only this latch can
        # increment it. The positive static bound excludes wraparound.
        # The header has already rejected an excessive count and skipped
        # zero. A one-trip loop has no live index at its exit.
        if count > 1 or not self.optimize:
            self.load(2, FP, slot)
            self.alu("+", 2, 1)
            self.store(FP, slot, 2)
            if bound is not None:self.load(3,FP,bound)
            self.repeat_bounds[len(self.insns)] = count - 1
            self.branch("<", 2, count if bound is None else 3, start, reg=bound is not None)
        if end is not None:self.mark(end)
        if not self.loops:self.in_group=False
        self.frame, self.locals, self.p.names = saved

    def close_owned(self, words):
        """Recheck the terminal effect even for programs loaded from physical IR."""
        from .sbpf import MEMSET
        check(self.typed_integers and not self.blocks and not self.loops
              and self.body_index == len(self.p.body) - 2 and len(words) == 5,
              "close_owned must immediately precede accept at checked entry")
        src, dst, signer = (self.account(name) for name in words[1:4])
        field = words[4]
        check(len(set(words[1:4])) == 3 and "signer" in signer.flags
              and {"prefix", "mut", "owned"} <= src.flags and {"mut", "owned"} <= dst.flags
              and field in src.fields and src.fields[field][1] == "pubkey",
              "invalid close_owned roles or authority")
        offset = src.fields[field][0]
        check(88 <= offset <= 88 + src.minimum - 32, "incomplete close_owned authority")
        # Preserve the entry authority. Reject even an indirect write through
        # a slice/record lowered to an array or raw store using the source.
        for _, row in self.p.body[:self.body_index]:
            check(row[0] not in ("create_pda", "invoke", "close", "close_pda", "move_lamports")
                  and row != ["__rbi_zero_tail", src.name], "effect before close_owned")
            if "=" in row and row[0] not in ("let", "var", "__rbi_call"):
                target = expression(row[:row.index("=")])
                check(not any(isinstance(n, ast.Name) and n.id == src.name for n in ast.walk(target)),
                      "source write before close_owned")

        # Keep the local machine contract self-contained, even when a
        # previous statement happened to load the same pointer or key.
        self.mark(self.label())
        x, y = self.base(src, 4), self.base(dst, 5)
        self.load(1, FP, self.pid)
        for base in (x, y):
            self.load(2, base, 2, 1)
            self.check("!=", 2, 1, 4)
            self.compare_keys((base, 40), (1, 0), self.error(9))
        self.load(2, x, 80)
        self.check("<", 2, src.minimum, 6)
        signed = self.base(signer, 5)
        self.load(2, signed, 1, 1)
        self.check("!=", 2, 1, 3)
        self.compare_keys((x, offset), (signed, 8), self.error(9))
        if y == 5 and signed == 5:
            self.base(dst, 5)
        self.load(2, x, 72)
        self.load(3, y, 72)
        self.alu("+", 2, 3, reg=True)
        self.check("<", 2, 3, 11, reg=True)
        self.store(y, 72, 2)
        self.const(2, 0)
        self.store(x, 72, 2)
        self.pointer(1, x, 88)
        self.load(3, x, 80)
        self.syscall(MEMSET)
        # No scratch register survives the syscall.
        self.const(2, 0)
        self.store(self.base(src, 4), 80, 2)
        self.called = True

    @staticmethod
    def stored_key_close(row):
        return (len(row) == 2 and row[0] == "close" and isinstance(row[1], ast.Call)
                and len(row[1].args) == 3)

    def close_policy(self, call, src, dst):
        """Recheck the authority and effect boundary after physical lowering."""
        suffix = [row[0] for _, row in self.p.body[self.body_index+1:]]
        check(self.typed_integers and not self.blocks and not self.loops and not self.p.group
              and suffix in (["accept"], ["__rbi_log64", "accept"])
              and isinstance(call.func, ast.Name) and call.func.id == "close",
              "stored-key close must be terminal at checked entry")
        check(not any("grow" in role.flags for role in self.p.accounts.values()),
              "effect before stored-key close")
        key = call.args[2]
        public = isinstance(key, ast.Call)
        bounty = False
        if public:
            check(isinstance(key.func, ast.Name) and key.func.id in ("public_refund", "public_bounty")
                  and len(key.args) == 1 and not key.keywords,
                  "expected public_refund(source.field) or public_bounty(source.flag)")
            bounty = key.func.id == "public_bounty"
            key = key.args[0]
        check(src.flags <= {"owned", "mut", "signer"} and ("signer" in dst.flags or public)
              and dst.flags <= {"owned", "mut", "signer"},
              "stored-key close requires fixed source and signed recipient or public_refund")
        check(isinstance(key, ast.Attribute) and isinstance(key.value, ast.Name)
              and key.value.id == src.name and key.attr not in ("owner", "key")
              and key.attr in src.fields and src.fields[key.attr][1] == ("u8" if bounty else "pubkey"),
              "public_bounty requires a stored source u8 field" if bounty else
              "close requires a stored source pubkey field")
        offset = src.fields[key.attr][0]
        check(88 <= offset <= 88 + src.size - (1 if bounty else 32), "incomplete close authority")
        # Permit compiler temporaries and read-only scans. In particular, no
        # preceding mutation can choose the refund key during this entry.
        for _, row in self.p.body[:self.body_index]:
            check(row[0] in ("", "let", "var", "require", "if", "else", "end", "for", "while", "done", "break")
                  or (len(row) == 3 and row[1] == "=" and isinstance(row[0], str) and row[0].isidentifier()),
                  "effect before stored-key close")
        return offset, bounty

    def statement(self, words):
        head = words[0]
        if self.selection:
            from .lookup import check_scope
            check_scope(self, head)
        # Never rely on a field layout or owner after a CPI can change them.
        terminal_log = False
        if head == "__rbi_log64" and self.body_index > 0:
            previous = self.p.body[self.body_index-1][1]
            terminal_log = previous[0] == "invoke" or self.stored_key_close(previous)
        if head not in ("else", "end") and not terminal_log:
            check(not self.called or (head == "close_pda"
                  and self.body_index == getattr(self, "_retire_after", None)),
                  "invoke must be the final operation on a path")
        if self.loops:
            if head=="invoke" and getattr(self,"in_group",False):
                node=expression(words[1:] if len(words)==2 and isinstance(words[1],ast.expr) else words)
                check(len(self.loops)==1 and (self.classic_payment(node) or (self.fixed_token_call(node) and self.account(node.args[0].id).target==bytes(32))),"group loop expects fixed payments")
                self.invoke(node)
                if self.reg_input:self.load(0,FP,self.in_data)
                return
            check(head not in ("close","close_pda","move_lamports","invoke","prove","accept"), "unsupported native loop effect")
            if head in ("else","end"):
                check(len(self.blocks) > self.loops[-1][-2], "branch crosses loop boundary")
        if self.zero_windows and self.body_index in self.zero_windows:
            from .tail_zero import emit
            emit(self, *self.zero_windows[self.body_index])
        elif head == "__rbi_lookup":
            from .lookup import begin
            begin(self, words)
        elif head == "__rbi_endlookup":
            check(self.selection and words == [head], "unexpected endlookup")
            self.selection = None
        elif head == "validate_pda" and "=" not in words:
            check(not self.blocks and not self.loops and not self.p.group,
                  "PDA validation must be unconditional")
            self.reg_input = False
            self.validate_pdas("".join(words[1:]))
            if self.optimize and self.p.inputs and not self.fixed:
                self.load(0, FP, self.in_data)
                self.reg_input = True
        elif head in ("for", "while"):
            self.begin_loop(words)
        elif words == ["done"]:
            self.end_loop()
        elif head == "break":
            # An inner loop can exit without bypassing a group header or
            # the group latch. Never accept a break in the outer pass.
            inner = (self.in_group and len(self.loops) > 1
                     and self.p.remaining[2] == "owned_group")
            check(words == ["break"] and self.typed_integers and self.loops and (not self.p.group or inner),
                  "break requires a checked native loop without groups or inside a complete owned group pass")
            self.jump(self.loop_exit())
        elif head in ("var", "let"):
            check(len(words) >= 4 and words[2] == "=", "expected var/let NAME = expression")
            name = self.p.declare(words[1])
            expr = expression(words[3:])
            if isinstance(expr, ProductWord):
                expr = product_value(self, expr)
            start=len(self.insns)
            key = None
            if self.intervals is not None and head == "let" and not self.slot_reuse:
                key = self.intervals.pure_key(expr)
            if key is not None and key in self.intervals.values:
                self.load(2, FP, self.locals[self.intervals.values[key]][0])
            else:
                packed = None
                if (self.packed_loads and self.intervals is not None and head == "let"
                        and isinstance(expr, ast.BinOp)):
                    from .packed_loads import field
                    packed = field(self, expr)
                if packed is None:
                    self.value(expr)
                else:
                    role, offset, width = packed
                    self.load(2, *self.relative_base(role, offset), width)
            if self.intervals is not None and head == "let":
                self.intervals.bind(name, expr)
                if self.field_facts is not None:
                    self.field_facts.bind(name, expr, self.intervals.ranges)
                if key is not None:
                    self.intervals.values[key] = name
            if self.modern and head=="let" and isinstance(expr,(ast.Name,ast.Constant,ast.Attribute)) and name not in self.uses:
                del self.insns[start:]
                return
            if self.modern and (self.fixed or not self.blocks) and head=="let":
                b=opt.bounds(expr,self.facts)
                if isinstance(expr,ast.Attribute):b=self.facts.get(ast.dump(expr))
                if b:self.facts[name]=b
            if self.fixed and head=="let" and not self.free:
                for old,r in list(self.pinned.items()):
                    if old not in self.successors:
                        del self.pinned[old]
                        self.free.append(r)
                        break
            if head=="let" and self.free and (self.fixed or not self.blocks):
                r=self.free.pop()
                self.pinned[name]=r
                if self.fixed and isinstance(expr,ast.Attribute):
                    op,_,src,off,imm,text=self.insns.pop()
                    self.emit(op,r,src,off,imm,text.replace(" r2,",f" r{r},"))
                else:self.mov(r,2)
                return
            previous = self.slot_reuse.get(self.body_index)
            slot = self.locals[previous][0] if previous is not None else self.reserve(8)
            self.group_bounds.discard(name)
            if self.p.group and head == "let":
                # Only a declared owned-group pass introduces the canonical
                # snapshot. A user's len(group) still has ordinary loop/error
                # semantics, even when its limit happens to match capacity.
                origin = (ast.unparse(expr) == "group_count()" and
                          (self.p.remaining[2] != "owned_group" or name == "__rbi_groups"))
                if origin or isinstance(expr, ast.Name) and expr.id in self.group_bounds:
                    self.group_bounds.add(name)
            self.locals[name] = (slot, head == "var")
            self.store(FP, slot, 2)
        elif head == "prove":
            if self.verify_all:return  # verified path-by-path before build returns
            check(not self.blocks and opt.prove(expression(words[1:]),self.proof_facts),
                  "cannot prove this comparison from top-level integer input guards")
        elif head == "require":
            code = 13
            if "else" in words:
                check(len(words) >= 4 and words[-2] == "else" and words[-1].isdigit()
                      and (16 <= int(words[-1]) <= 0x7fffffff or (self.typed_integers and words[-1]=="11")), "expected else ERROR (16..2147483647)")
                code = int(words[-1])
                words = words[:-2]
            test=expression(words[1:])
            if self.intervals is None or not self.intervals.proves(self.p.body, self.body_index, test):
                self.condition(test, self.error(self.abi_errors.get("custom."+str(code),code)))
            if self.intervals is not None:
                self.intervals.learn(self.p.body, self.body_index, test)
                if self.field_facts is not None:
                    from .typed_ranges import comparison, ordered_guard
                    original = ordered_guard(self.p.body, self.body_index, test) if comparison(test) else None
                    self.field_facts.learn(original if original is not None else test, self.intervals.ranges)
            if not self.blocks:
                opt.learn(test,set(self.proof_facts),self.proof_facts)
            if self.modern and (not self.blocks or self.fixed):
                immutable=set(self.p.inputs)
                if self.fixed or not self.blocks:
                    immutable.update(self.pinned)
                    immutable.update(k for k,(_,mutable) in self.locals.items() if not mutable)
                opt.learn(test,immutable,self.facts)
                if self.fixed and isinstance(test.left,ast.Attribute):
                    key=ast.dump(test.left)
                    opt.learn(ast.Compare(ast.Name(key,ast.Load()),test.ops,test.comparators),{key},self.facts)
        elif head == "if":
            check(len(self.blocks) < 64, "too many nested branches")
            otherwise = self.label()
            test = expression(words[1:])
            target = otherwise
            if self.prefix_guards:
                from .prefix_loops import permanent
                if permanent(self, test):
                    target = self.loop_exit()
            self.condition(test, target)
            self.blocks.append((otherwise, self.frame, self.locals.copy(), self.p.names.copy(), None))
        elif head in ("else", "end"):
            check(self.blocks and len(words) == 1, f"unexpected {head}")
            label, self.frame, self.locals, self.p.names, then_called = self.blocks.pop()
            if head == "else":
                check(then_called is None, "duplicate else")
                end = self.label()
                self.jump(end)
                self.blocks.append((end, self.frame, self.locals.copy(), self.p.names.copy(), self.called))
                self.called = False
            else:
                self.called = self.called or bool(then_called)
            self.mark(label)
        elif head=="create_pda":
            if self.token_creation:
                from .token_pda import create
            else:
                from .fresh import create
            check(len(words)==2,"expected create_pda")
            create(self,words[1])
        elif head == "__rbi_call":
            from .wide_calls import invoke
            invoke(self, words)
        elif head == "__rbi_text":
            from .ir import valid_text
            from .sbpf import LOG_TEXT, LOG_PUBKEY
            check(self.typed_integers and not self.loops and not self.p.group
                  and not self.p.contracts and len(words) == 2 and valid_text(words[1])
                  and all(row[0] in ("__rbi_text", "else", "end", "accept")
                          for _, row in self.p.body[self.body_index+1:]),
                  "logging must terminate a checked path")
            args = words[1].args
            data = bytes.fromhex(args[0].value)
            if len(args) == 3:
                key = args[1].id
                check(key in self.p.inputs and self.p.inputs[key][1] == "u64",
                      "log_ascii8 requires a direct u64 input")
                offset = len(data)
                data += bytes(8) + bytes.fromhex(args[2].value)
            if data:
                saved = self.frame
                slot = self.reserve(len(data))
                for i in range(0, len(data), 8):
                    self.frame_const(slot + i, int.from_bytes(data[i:i+8], "little"))
                if len(args) == 3:
                    self.load(4, FP, self.in_data)
                    self.load(4, 4, self.p.inputs[key][0])
                    self.const(3, 0x8080808080808080)
                    self.alu("&", 3, 4, reg=True)
                    self.check("!=", 3, 0, 8)
                    self.store(FP, slot + offset, 4)
                self.pointer(1, FP, slot)
                self.const(2, len(data))
                self.syscall(LOG_TEXT)
                self.frame = saved
            else:
                self.load(1, FP, self.pid)
                self.syscall(LOG_PUBKEY)
        elif head == "__rbi_log64":
            from .ir import valid_word_log
            from .sbpf import LOG64
            check(self.typed_integers and len(words) == 2 and valid_word_log(words[1])
                  and not self.blocks and not self.loops and not self.p.group
                  and self.body_index == len(self.p.body) - 2,
                  "expected terminal checked log64")
            for reg, arg in enumerate(words[1].args, 1):
                if isinstance(arg, ast.Constant):
                    self.const(reg, arg.value)
                else:
                    check(arg.id in self.locals and not self.locals[arg.id][1],
                          "log64 requires immutable word snapshots")
                    self.load(reg, FP, self.locals[arg.id][0])
            self.syscall(LOG64)
        elif head == "__rbi_close_owned":
            self.close_owned(words)
        elif head == "__rbi_zero_tail":
            from .sbpf import MEMSET
            check(self.typed_integers and not self.loops and len(words) == 2 and isinstance(words[1], str),
                  "expected checked zero_tail account")
            account = self.account(words[1])
            check({"mut", "owned"} <= account.flags and account.minimum
                  and account.flags.intersection({"prefix", "grow"}),
                  "zero_tail requires a writable owned prefix or grow layout")
            # Entry checked the prefix or grew the account after parsing all
            # pointers. Both guarantee length >= minimum before this borrow.
            done = self.label()
            base = self.base(account)
            self.load(3, base, 80)
            self.branch("==", 3, account.minimum, done)
            self.alu("-", 3, account.minimum)
            self.pointer(1, base, 88 + account.minimum)
            self.const(2, 0)
            self.syscall(MEMSET)
            if self.reg_input:
                self.load(0, FP, self.in_data)
            self.mark(done)
        elif head == "move_lamports":
            check(self.typed_integers and len(words)==2 and isinstance(words[1],ast.Call),"expected move_lamports(source, recipient, amount)")
            args=words[1].args
            check(len(args)==3 and all(isinstance(x,ast.Name) for x in args[:2]),"expected source, recipient, amount")
            src,dst=(self.account(n.id) for n in args[:2])
            check(src!=dst and {"mut","owned"}<=src.flags and "mut" in dst.flags,"expected distinct writable accounts and owned source")
            arg=args[2]
            check((isinstance(arg,ast.Name) and (self.p.inputs.get(arg.id, (None, None))[1] == "u64"
                   or arg.id in self.pinned or (arg.id in self.locals and not self.locals[arg.id][1]))) or
                  (isinstance(arg,ast.Attribute) and self.field(arg)[2]=="u64"),"expected u64 amount")
            self.value(args[2])
            x,y=self.base(src,4),self.base(dst,5)
            self.load(3,x,72)
            self.check("<",3,2,11,reg=True)
            self.alu("-",3,2,reg=True)
            self.store(x,72,3)
            self.load(3,y,72)
            self.alu("+",3,2,reg=True)
            self.check("<",3,2,11,reg=True)
            self.store(y,72,3)
        elif head in ("close","close_pda"):
            check(len(words)==2 and isinstance(words[1],ast.Call),"expected close(state, recipient)")
            call=words[1]
            bound = self.stored_key_close(words)
            check(not call.keywords and (bound or len(call.args)==2)
                  and all(isinstance(x,ast.Name) for x in call.args[:2]),"expected two accounts")
            src,dst=(self.account(n.id) for n in call.args[:2])
            check(src!=dst and {"owned","mut"}<=src.flags and "mut" in dst.flags,"close requires distinct writable accounts and owned source")
            if head=="close_pda":
                check(self.typed_integers and src.name in self.signed,"close_pda requires a local PDA")
            elif not bound:check("signer" in src.flags,"close requires the state signature")
            check(src.size is not None and src.size<=4096,"close requires fixed layout up to 4096 bytes")
            if bound:
                offset, bounty = self.close_policy(call, src, dst)
            x,y=self.base(src,4),self.base(dst,5)
            if bound and bounty:
                self.load(2,x,offset,1)
                self.const(3,1)
                self.check("!=",2,3,9,reg=True)
            elif bound:
                self.compare_keys((x, offset), (y, 8), self.error(9))
            self.load(2,x,72)
            self.load(3,y,72)
            self.alu("+",2,3,reg=True)
            self.check("<",2,3,11,reg=True)
            self.store(y,72,2)
            self.const(2,0)
            if bound and src.size >= 256:
                # For at least 32 word stores, pay one bounded memset and
                # reload the source base before clearing its header.
                from .sbpf import MEMSET
                self.pointer(1, x, 88)
                self.const(3, src.size)
                self.syscall(MEMSET)
                self.const(2, 0)
                x = self.base(src, 4)
            else:
                for off in range(0,src.size//8*8,8):self.store(x,88+off,2)
                # Clear only the declared bytes, with aligned suffix stores.
                off = src.size // 8 * 8
                for width in (4, 2, 1):
                    if src.size - off >= width:
                        self.store(x, 88 + off, 2, width)
                        off += width
            for off in (72,80,40,48,56,64):self.store(x,off,2)
            self.called=True
        elif head == "invoke":
            node=expression(words[1:] if len(words)==2 and isinstance(words[1],ast.expr) else words)
            if self.invoke(node):
                check(not self.payment_pending, "owner invocation during token transfer")
                return
            if self.typed_integers and (self.payment_pending or self.next_transfer):
                check(self.fixed_token_call(node),"unsupported CPI sequence or nonterminal extension-capable transfer")
                self.payment_pending=self.next_transfer
                self.called=not self.next_transfer
                if self.reg_input and self.next_transfer:self.load(0,FP,self.in_data)
            elif self.payment_pending:
                check(self.classic_payment(node),"second leg must be a classic SPL transfer")
                self.payment_pending=False
                self.called=True
            elif self.next_transfer and self.classic_payment(node):
                self.payment_pending=True
                if self.reg_input:
                    # Reload only if the next invocation reads instruction data.
                    nxt=self.p.body[self.body_index+1][1][1]
                    if not self.late or self.p.functions or not isinstance(nxt,ast.Call) or any(
                            isinstance(t,ast.Name) and t.id in self.p.inputs for t in ast.walk(nxt)):
                        self.load(0,FP,self.in_data)
            else:self.called=True
        elif "=" in words:
            pos = words.index("=")
            self.assign(expression(words[:pos]), expression(words[pos+1:]))
        else:
            raise ValueError(f"unknown statement '{head}'")

    def build(self, verify_all=False):
        self.verification = None
        self.lookup_accounts = {}
        self.ordered_passes = []
        self.record_reuse = {}
        self.last_record = None
        self.record_accesses = {}
        if self.record_bounds and self.typed_ranges and self.typed_integers and self.optimize and self.native_loops:
            from .record_bounds import plan
            self.record_accesses = plan(self.p)
        record_loops = {a.loop for a in self.record_accesses.values()}
        self.selection = None
        self.verify_all = verify_all or bool(self.p.contracts)
        if self.typed_integers:
            check(not self.verify_all, "typed integer verification is not supported")
        from .ir import is_tail_store
        # Retain pairs of section indices, not raw PCs. Load forwarding
        # relocates sections, and tracing may add markers within a statement.
        self.write_sections = []
        # Keep linked key guards and their actual accesses in one location.
        # A prefix scan includes the count snapshot reload and loop latch.
        from .collections import key_intervals
        key_lines = key_intervals(self.p.body) if self.indexed and self.typed_integers else set()
        writes = {line for line, row in self.p.body if is_tail_store(row)}
        if writes:
            check(not self.verify_all and not any(row[0] == "prove" for _, row in self.p.body),
                  "tail store verification is not supported")
        closures = {line for line, row in self.p.body
                    if row[0] == "__rbi_close_owned" or self.stored_key_close(row)}
        if closures:
            check(not self.verify_all and not any(row[0] == "prove" for _, row in self.p.body),
                  "close_owned verification is not supported")
            writes.update(closures)
        if any(row[0] == "__rbi_zero_tail" for _, row in self.p.body):
            writes.update(line for line, row in self.p.body if row[0] == "__rbi_zero_tail")
            check(not self.verify_all and not any(row[0] == "prove" for _, row in self.p.body),
                  "zero_tail verification is not supported")
        if self.indexed:
            check(not self.verify_all and not any(w[0]=="prove" for _,w in self.p.body),
                  "indexed collection verification is not supported")
        if self.native_loops:
            check(not self.verify_all and not any(w[0]=="prove" for _,w in self.p.body),
                  "native loop verification is not supported")
        if self.verify_all:
            from copy import deepcopy
            original = deepcopy(self.p)
        self.sections.append(("account checks", 0))
        self.clock=None
        needs_clock = self.typed_integers and any(
            isinstance(x, ast.Call) and isinstance(x.func, ast.Name)
            and x.func.id in ("clock_slot", "clock_unix_timestamp")
            for _, row in self.p.body for t in row if isinstance(t, ast.expr) for x in ast.walk(t)
        )
        if any(row[0] == "create_pda" for _, row in self.p.body):
            from .token_pda import prepare
            self.token_creation = prepare(self)
        if self.token_creation or self.header_rules or self.counted_input or needs_clock or self.dispatch_tail or self.allow_trailing_input or self.p.remaining or any(a.minimum or a.alias or a.pinned or a.interface or "token_interface" in a.flags for a in self.p.accounts.values()) or not schedule.layout(self):self.parse_input()
        if needs_clock:
            self.clock=self.reserve(40)
            self.pointer(1,FP,self.clock)
            self.emit(0x85,imm=0xd56b5fe9,text="call sol_get_clock_sysvar")
            self.check("!=",0,0,13)
        self.called = False
        line = 0
        saved_body=self.p.body
        try:
            ordered = {i: "".join(row[1:]) for i, (_, row) in enumerate(self.p.body)
                       if row[0] == "validate_pda" and "=" not in row}
            self.ordered_pdas = set(ordered.values())
            if self.token_creation:
                self.ordered_pdas.add(self.token_creation[1].name)
            if ordered:
                names = [name for _, name, _ in self.p.pdas]
                check(self.typed_integers and not self.p.group and len(ordered) == len(self.ordered_pdas)
                      and self.ordered_pdas.issubset(names), "invalid ordered PDA validation")
                # Decoded IR must not write through an account or invoke any
                # program before the unconditional validation barrier.
                for _, row in self.p.body[:max(ordered)]:
                    # Wide calls can only write a pair of mutable locals.
                    # invoke() checks both targets and emit() restricts the
                    # callee to pure scalar expressions in an isolated frame.
                    check(row[0] in ("let", "var", "require", "if", "else", "end", "for", "while", "done", "break", "validate_pda", "__rbi_call")
                          or (len(row) == 3 and row[1] == "=" and isinstance(row[0], str)
                              and row[0].isidentifier()), "account effect before PDA validation")
            self.validate_pdas()
            # Explicit validation points reload the input pointer after the syscall.
            if self.optimize and self.p.inputs and not self.fixed:
                self.sections.append(("input pointer", len(self.insns)))
                self.load(0, FP, self.in_data)
                self.reg_input = True
            if self.modern and self.late and not self.fixed:
                anchor=None
                for a in self.p.accounts.values():
                    if a.reg is not None:anchor,delta=a.reg,0
                    elif anchor is not None:self.relative[a.name]=(anchor,delta)
                    if a.size is None:anchor=None
                    elif anchor is not None:delta+=10336+((a.size+7)&~7)
            if self.fixed and self.late and self.compact_errors:
                self.p.body=schedule.peel_dispatch(self.p)
            scopes=[]
            uses=schedule.live_after(self.p.body) if self.fixed else {}
            self.payment_pending=False
            # Keep existing binaries stable when even the sum of declared
            # locals fits the remaining frame. Typed locals are stack-only.
            self.slot_reuse = {}
            self.scan_skips = set()
            skipped = set()
            # No CPI can mutate checked group members or instruction data.
            # Only immutable locals participate in word range facts.
            local_ranges = (self.typed_ranges and self.optimize and self.typed_integers
                            and (not self.p.group or self.p.remaining[2] == "owned_group"))
            if (local_ranges
                    and self.abi_errors.get("custom.11", 11) == 11):
                self.p.body, skipped = specialize(self.p, writes, word_proofs=self.word_proofs)
            if self.typed_integers and not self.modern:
                declared = sum(row[0] in ("let", "var") for _, row in self.p.body)
                if self.frame + 8 * declared > 4096:
                    self.slot_reuse = schedule.local_storage(self.p.body)
            if self.prefix_loops and local_ranges and self.native_loops and not self.slot_reuse:
                from .prefix_loops import guards
                self.prefix_guards = guards(self.p.body, skipped)
            facts = None
            selection_gates, erased = set(), set()
            if (self.record_bounds and local_ranges and not self.modern and not self.free
                    and not self.slot_reuse and not self.outlining):
                from .selected import selections, dead_addresses
                selected = selections(self.p, skipped, saved_body)
                self.record_accesses.update(selected)
                selection_gates = {s.loop for s in selected.values()}
                erased = dead_addresses(saved_body, self.record_accesses)
            if local_ranges:
                from .typed_ranges import Facts
                facts = Facts(self.p)
                self.native_facts = facts.native
                if self.field_ranges:
                    from .field_ranges import FieldRanges
                    self.field_facts = FieldRanges(self.p, facts.native)
            self.path = None
            if (self.path_bounds and self.optimize and (self.modern or local_ranges)
                    and not self.native_loops and not self.outlining and not self.slot_reuse
                    and not self.indexed and not self.header_rows and not self.p.group):
                from .path_bounds import PathBounds
                self.path = PathBounds(self.p)
            # Same scalar eligibility as path bounds. This pass never
            # guesses facts about native back edges, dynamic/group storage,
            # outlined functions or transformed declaration lifetimes.
            self.relational = None
            if (self.relational_bounds and local_ranges and not self.native_loops
                    and not self.outlining and not self.slot_reuse and not self.indexed
                    and not self.header_rows and not self.p.group):
                from .relational_bounds import RelationalBounds
                self.relational = RelationalBounds(self.p, quotient_relations=self.quotient_relations,
                                                   extended_bounds=self.extended_bounds)
            for idx,(line, words) in enumerate(self.p.body[:-1]):
                if idx in skipped or idx in self.scan_skips or idx in self.header_rows:
                    continue
                if self.tail_zero and local_ranges and self.native_loops and words[0] == "for":
                    from .tail_zero import window
                    clear = window(self, idx)
                    if clear is not None:
                        store, spec = clear
                        self.zero_windows[store] = spec
                        self.scan_skips.update(range(idx+1, store))
                        self.scan_skips.add(store+1)
                        continue
                if idx in erased:
                    self.p.declare(words[1])
                    continue
                self.body_index=idx
                self.next_transfer=self.p.body[idx+1][1][0]=="invoke"
                if self.fixed and words[0] in ("else","end") and scopes:
                    prior_facts,pinned,free=scopes[-1]
                    self.facts=prior_facts.copy()
                    self.pinned=pinned.copy()
                    self.free=free.copy()
                    if words[0]=="end":scopes.pop()
                if self.fixed and (words[0]=="if" or "=" in words and words[0] not in ("let","var")):
                    self.facts={k:v for k,v in self.facts.items() if isinstance(k,tuple) or k.isidentifier()}
                section = len(self.sections)
                self.sections.append((f"line {line} {words[0]}", len(self.insns)))
                if idx in self.zero_windows:
                    # The private index, stride and optional offset let
                    # would all be initialized before the first bounds
                    # check. No outer local lives below this watermark.
                    count = 3 if isinstance(self.zero_windows[idx][1], ast.Name) else 2
                    self.expired_loop_slots[section] = tuple(-self.frame - 8*(i+1) for i in range(count))
                if self.modern or self.slot_reuse:
                    words=[opt.Fold().visit(t) if isinstance(t,ast.expr) else t for t in words]
                if self.fixed and words[0]=="if":scopes.append((self.facts.copy(),self.pinned.copy(),self.free.copy()))
                self.successors=uses.get(line,set())
                # Check each dynamic write using its original full interval.
                self.intervals = (None if line in writes or words[0] in
                                  ("__rbi_zero_tail", "__rbi_close_owned") else facts)
                if self.field_facts is not None:
                    self.field_facts.before(words)
                if self.path is not None and (not local_ranges or self.intervals is not None):
                    self.path.before(words)
                if self.relational is not None:
                    self.relational.before(words,line)
                self.statement(words)
                if self.path is not None:
                    self.path.after(words)
                if self.writable_guard == idx:
                    for a in self.p.accounts.values():
                        if "mut" in a.flags:
                            self.load(2, self.base(a), 2, 1)
                            self.check("!=", 2, 1, self.abi_errors.get("mut."+a.name, 4))
                    self.writable_guard = None
                if idx in selection_gates and words[0] == "require":
                    from .selected import forward_guard
                    forward_guard(self, self.sections[section][1])
                if facts is not None:
                    if words[0] == "if":
                        from .typed_ranges import comparison, ordered_guard
                        test = expression(words[1:])
                        guard = ordered_guard(self.p.body, idx, test) if comparison(test) else None
                        condition = guard if guard is not None else test
                        facts.enter(condition)
                        if self.field_facts is not None:
                            self.field_facts.enter()
                            self.field_facts.learn(condition, facts.ranges)
                    elif words[0] in ("for", "while") and idx+2 not in self.scan_skips:
                        facts.enter()
                        if (self.path_bounds and not self.p.group and not self.slot_reuse
                                and not self.outlining and not self.header_rows and not key_lines):
                            facts.loop_index(words)
                        elif idx in record_loops:
                            facts.ranges[words[1]] = (0, int(words[-1])-1)
                    elif words[0] == "else":
                        facts.otherwise()
                        if self.field_facts is not None:
                            self.field_facts.otherwise()
                    elif words[0] in ("end", "done"):
                        facts.leave()
                        if words[0] == "end" and self.field_facts is not None:
                            self.field_facts.leave(facts.ranges)
                if (line in writes or words[0] == "__rbi_lookup" or idx in self.ordered_passes
                        or idx in self.record_accesses or idx in record_loops or idx in selection_gates
                        or (line in key_lines and self.sections[section][1] < len(self.insns))
                        or (self.register_alloc and words[0] in ("__rbi_zero_tail", "__rbi_close_owned"))):
                    self.write_sections.append((section, len(self.sections)))
            check(all("fresh" not in acc.flags or acc.name in self.created for acc in self.p.accounts.values()),"uninitialized fresh account")
            check(not self.loops, "missing done")
            check(not self.selection, "missing endlookup")
            check(not self.blocks, "missing end")
            if self.borsh and self.borsh["store"]:
                from .borsh import store
                store(self, self.borsh)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"line {line}: {exc}") from exc
        finally:
            # Native bodies emitted by link() have independent temporaries.
            self.intervals = None
            self.path = None
            self.field_facts = None
            if self.relational is not None:
                self.relational_report = dict(queries=self.relational.queries,
                    unknown=self.relational.unknown,proofs=self.relational.proofs,
                    complete_slice=self.relational.active)
            self.relational = None
            self.p.body=saved_body
        # Inlining the last ratio must not disable the live-range allocator
        # on the surrounding function, including its early rejection paths.
        if self.ratios or (self.lowered_ratio and self.modern and self.fixed and self.late):
            from .localopt import optimize
            if self.modern and self.late:
                optimize(self)
                if self.fast_returns and self.fixed and not self.repeat_bounds:
                    schedule.inline_returns(self)
                    if self.specialize and self.compact_errors:
                        from .localopt import shorten_dispatch, reuse_zero
                        shorten_dispatch(self)
                        reuse_zero(self)
                        if self.live_alloc:
                            from .localopt import allocate
                            allocate(self)
                            if self.paired:
                                from .paired import optimize as pair_ratios
                                if self.adaptive:
                                    from .adaptive import optimize as adapt
                                    adapt(self)
                                pair_ratios(self)
                                if self.global_alloc:
                                    from .flow import optimize as flow
                                    flow(self)
        elif self.fixed:
            if not self.repeat_bounds:schedule.coalesce(self)
            if self.late:
                terminal.forward(self)
                schedule.inline_returns(self)
                if not self.repeat_bounds:terminal.dead_copies(self)
                if self.compact_errors:terminal.tails(self)
        elif self.modern and self.late:
            schedule.dead_addresses(self)
            schedule.pair_keys(self)
            schedule.snapshots(self)
            schedule.forward_loads(self)
        if self.optimize and self.indexed and self.p.binary_ir and not self.typed_integers and not self.ratios:
            schedule.pair_keys(self)
            schedule.forward_loads(self)
        if self.slot_reuse and self.optimize:
            # Reuse the existing basic-block pass. It invalidates loads at
            # every join and syscall and remaps labels and loop latches.
            schedule.forward_loads(self)
        check(self.writable_guard is None, "missing writable checks after guards")
        self.sections.append(("returns", len(self.insns)))
        if self.register_alloc and self.typed_integers and self.optimize:
            from .registers import allocate
            allocate(self)
        if self.fixed_store_checks and self.optimize and self.typed_ranges and self.typed_integers:
            from .store_bounds import elide
            elide(self)
        if self.fixed_layout:
            from .fixed_layout import fold
            fold(self)
        if self.compact_words:
            from .word_ops import compact_words
            compact_words(self)
        if self.frame_registers:
            from .frame_registers import promote
            promote(self)
        if self.shift_pairs or self.flow_values:
            from .shift_pairs import compact_shifts
            compact_shifts(self)
        if self.flow_values:
            from .known_bits import simplify
            simplify(self)
        if self.operand_reuse and self.typed_integers:
            from .operands import reuse
            reuse(self)
        check(not self.p.remaining or self.tail_used,"unused remaining signer list")
        code, assembly = self.link()
        if self.verify_all:
            try:
                from .verify import verify
            except ImportError as exc:
                raise ValueError("contracts require z3-solver (install rootbit-solana[verify])") from exc
            self.verification = verify(original)
        return elf(code), assembly


def compile_program(blob, optimize=True, *, compact_math=False, register_alloc=False,
                    typed_ranges=False, reuse_literals=False, word_proofs=False, prefix_loops=False,
                    packed_loads=False, wide_ratio=False, tail_zero=False, private_spills=False,
                    field_ranges=False, inline_bump=False, compact_cpi=False, compact_ratios=False,
                    path_bounds=False, bounded_ratios=False, scalar_cleanup=False, relational_bounds=False,
                    fixed_layout=False, result_words=False, compact_words=False, frame_registers=False,
                    quotient_relations=False, source_reuse=False, extended_bounds=False, frame_values=False,
                    shift_pairs=False, flow_values=False, operand_reuse=False, wire_seeds=False, cpi_slots=False):
    """Keep the public option defaults visible and use the shared validation path."""
    return configured_program(**locals()).build()


def configured_program(blob, optimize=True, *, compact_math=False, register_alloc=False,
                    typed_ranges=False, reuse_literals=False, word_proofs=False, prefix_loops=False,
                    packed_loads=False, wide_ratio=False, tail_zero=False, private_spills=False,
                    field_ranges=False, inline_bump=False, compact_cpi=False, compact_ratios=False,
                    path_bounds=False, bounded_ratios=False, scalar_cleanup=False, relational_bounds=False,
                    fixed_layout=False, result_words=False, compact_words=False, frame_registers=False,
                    quotient_relations=False, source_reuse=False, extended_bounds=False, frame_values=False,
                    shift_pairs=False, flow_values=False, operand_reuse=False, wire_seeds=False, cpi_slots=False):
    check(type(compact_math) is bool, "expected explicit compact arithmetic policy")
    check(type(register_alloc) is bool, "expected explicit register policy")
    compiler = Compiler(Program(blob), optimize)
    compiler.compact_math = compact_math
    compiler.register_alloc = register_alloc
    check(type(scalar_cleanup) is bool and (not scalar_cleanup or
          optimize and register_alloc and typed_ranges and compiler.typed_integers),
          "scalar cleanup requires checked integers, registers and typed ranges")
    compiler.scalar_cleanup = scalar_cleanup
    check(type(compact_words) is bool and (not compact_words or
          optimize and register_alloc and typed_ranges and compiler.typed_integers),
          "compact words require checked integers, registers and typed ranges")
    compiler.compact_words = compact_words
    check(type(frame_registers) is bool and (not frame_registers or
          optimize and register_alloc and typed_ranges and compiler.typed_integers),
          "frame registers require optimized checked integers, registers and typed ranges")
    compiler.frame_registers = frame_registers
    check(type(source_reuse) is bool and (not source_reuse or frame_registers),
          "source reuse requires frame registers")
    compiler.source_reuse = source_reuse
    check(type(frame_values) is bool and (not frame_values or source_reuse),
          "frame values require source reuse")
    compiler.frame_values = frame_values
    check(type(shift_pairs) is bool and (not shift_pairs or frame_values),
          "shift pairs require frame values")
    check(type(flow_values) is bool and (not flow_values or frame_values),
          "flow values require frame values")
    compiler.shift_pairs = shift_pairs
    compiler.flow_values = flow_values
    check(type(operand_reuse) is bool and (not operand_reuse or flow_values),
          "operand reuse requires flow values")
    compiler.operand_reuse = operand_reuse
    check(type(fixed_layout) is bool and (not fixed_layout or
          optimize and typed_ranges and compiler.typed_integers),
          "fixed layout requires optimized checked integers with typed ranges")
    compiler.fixed_layout = fixed_layout
    check(type(result_words) is bool and (not result_words or fixed_layout and scalar_cleanup),
          "result words require fixed layout and scalar cleanup")
    compiler.result_words = result_words
    check(type(private_spills) is bool and (not private_spills or register_alloc and typed_ranges),
          "private spills require registers and typed ranges")
    compiler.private_spills = private_spills
    check(type(field_ranges) is bool and (not field_ranges or typed_ranges),
          "field ranges require typed ranges")
    compiler.field_ranges = field_ranges
    check(type(typed_ranges) is bool, "expected explicit typed range policy")
    compiler.typed_ranges = typed_ranges
    check(type(word_proofs) is bool and (not word_proofs or typed_ranges),
          "word proofs require typed ranges")
    compiler.word_proofs = word_proofs
    check(type(prefix_loops) is bool and (not prefix_loops or typed_ranges),
          "prefix loops require typed ranges")
    compiler.prefix_loops = prefix_loops
    check(type(packed_loads) is bool and (not packed_loads or typed_ranges),
          "packed loads require typed ranges")
    compiler.packed_loads = packed_loads
    check(type(inline_bump) is bool, "expected explicit bump policy")
    compiler.inline_bump = inline_bump
    check(type(compact_cpi) is bool, "expected CPI compaction policy")
    compiler.compact_cpi = compact_cpi
    check(type(wire_seeds) is bool and type(cpi_slots) is bool, "expected explicit seed and CPI policy")
    compiler.wire_seeds = wire_seeds and optimize and compiler.typed_integers
    compiler.cpi_slots = cpi_slots and optimize and compiler.typed_integers
    check(type(wide_ratio) is bool and (not wide_ratio or typed_ranges),
          "wide ratio requires typed ranges")
    compiler.wide_ratio = wide_ratio
    check(type(compact_ratios) is bool and (not compact_ratios or
          optimize and typed_ranges and compiler.typed_integers),
          "compact ratios require optimized checked integers with typed ranges")
    compiler.compact_ratios = compact_ratios
    check(type(path_bounds) is bool and (not path_bounds or optimize and typed_ranges and compiler.typed_integers),
          "path bounds require optimized checked integers with typed ranges")
    check(type(bounded_ratios) is bool and (not bounded_ratios or path_bounds),
          "bounded ratios require path bounds")
    compiler.path_bounds = path_bounds
    compiler.bounded_ratios = bounded_ratios
    check(type(relational_bounds) is bool and (not relational_bounds or
          optimize and typed_ranges and compiler.typed_integers),
          "relational bounds require optimized checked integers with typed ranges")
    compiler.relational_bounds = relational_bounds
    check(type(quotient_relations) is bool and (not quotient_relations or relational_bounds),
          "quotient relations require relational bounds")
    compiler.quotient_relations = quotient_relations
    check(type(extended_bounds) is bool and (not extended_bounds or quotient_relations),
          "extended bounds require quotient relations")
    compiler.extended_bounds = extended_bounds
    check(type(tail_zero) is bool and (not tail_zero or typed_ranges),
          "tail zero requires typed ranges")
    compiler.tail_zero = tail_zero
    check(type(reuse_literals) is bool and (not reuse_literals or register_alloc and typed_ranges),
          "literal reuse requires registers and typed ranges")
    compiler.reuse_literals = reuse_literals
    return compiler

