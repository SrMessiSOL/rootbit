"""Restricted, conservative sBPFv3 ELF postcondition checker (offline).

Trust the VM ABI and Z3, not the emitter. See scale/ELF_CONTRACTS.md.
This is not a loader, a general verifier, or an execution/exploitation tool.
"""
from __future__ import annotations

import argparse
import hashlib
import gzip
import heapq
import json
import struct
from dataclasses import dataclass
from pathlib import Path

import z3

WORD = 1 << 64
MASK = WORD - 1
LD = {0x71: 1, 0x69: 2, 0x61: 4, 0x79: 8}
ST = {0x73: 1, 0x6B: 2, 0x63: 4, 0x7B: 8}
STI = {0x72: 1, 0x6A: 2, 0x62: 4, 0x7A: 8}
# All are 64-bit register-only operations in v3; only + and - are
# needed exactly for these linear contracts. Other outputs are havoced.
ALU = {0x07, 0x17, 0x27, 0x37, 0x47, 0x57, 0x67, 0x77, 0x97, 0xA7, 0xC7}
JCC = {0x15, 0x25, 0x35, 0x55, 0xA5, 0xB5}
DATA = 96
RESERVE = 10240
FRAME = 4096


class Unsupported(ValueError):
    """Refuse to certify outside the explicitly modeled subset."""


def need(condition, message):
    if not condition:
        raise Unsupported(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def number(value):
    return z3.IntVal(value)


@dataclass(frozen=True)
class Pointer:
    region: str
    offset: int


@dataclass(frozen=True)
class Insn:
    op: int
    d: int
    s: int
    off: int
    imm: int
    wide: int | None = None

    @property
    def size(self):
        return 2 if self.wide is not None else 1


class Image:
    def __init__(self, raw):
        self.raw = bytes(raw)
        need(len(raw) >= 128, 'short ELF')
        ident, typ, machine, ver, entry, phoff, shoff, flags, eh, ph, phnum, sh, shnum, stridx = struct.unpack_from('<16sHHIQQQIHHHHHH', raw)
        need(ident[:7] == b'\x7fELF\x02\x01\x01' and ident[7:] == bytes(9), 'ELF identification')
        need((typ, machine, ver, flags, eh, ph, phnum) == (3, 247, 1, 3, 64, 56, 1), 'not minimal sBPFv3 ELF')
        need((phoff, shoff, sh, shnum, stridx) == (64, 0, 0, 0, 0), 'unsupported ELF headers')
        ptype, perms, offset, addr, phys, size, memsz, align = struct.unpack_from('<IIQQQQQQ', raw, phoff)
        need((ptype, perms, offset, align) == (1, 1, 120, 8), 'unsupported segment')
        need(addr == phys == entry == 0x100000000 and size == memsz == len(raw)-offset and size % 8 == 0, 'unsupported segment bounds/entry')
        rows = list(struct.iter_unpack('<BBhi', raw[offset:]))
        self.instructions = {}
        pc = 0
        while pc < len(rows):
            op, regs, off, imm = rows[pc]
            d, s = regs & 15, regs >> 4
            need(d <= 10 and s <= 10, f'invalid register at {pc}')
            wide = None
            if op == 0x18:
                need((s, off) == (0, 0) and pc+1 < len(rows), f'bad lddw at {pc}')
                hi = rows[pc+1]
                need(hi[:3] == (0, 0, 0), f'bad lddw continuation at {pc}')
                wide = (imm & 0xffffffff) | ((hi[3] & 0xffffffff) << 32)
                need(d != 10, 'write to frame pointer')
            else:
                self.validate_opcode(pc, op, d, s, off, imm)
            self.instructions[pc] = Insn(op, d, s, off, imm, wide)
            pc += 2 if wide is not None else 1
        self.end = len(rows)
        self.entries = sorted({0} | {pc+1+i.imm for pc,i in self.instructions.items() if i.op == 0x85})
        need(all(p in self.instructions for p in self.entries), 'call target not a decoded instruction')
        self.leaves = {}
        self.clobbers = {}
        self.main = self.walk(0, leaf=False)
        self.order = self.topological(self.main)
        for pc in self.main:
            i = self.instructions[pc]
            if i.op == 0x85:
                target = pc + 1 + i.imm
                need(target != 0, 'recursive call')
                if target not in self.leaves:
                    self.leaves[target] = self.walk(target, leaf=True)
                    self.clobbers[target] = sorted({self.instructions[k].d for k in self.leaves[target]
                        if self.instructions[k].d < 6 and (self.instructions[k].op in (0x18,0xB7,0xBF) or self.instructions[k].op & ~8 in ALU)})

    @staticmethod
    def validate_opcode(pc, op, d, s, off, imm):
        base = op & ~8
        if op in LD:
            need(d != 10 and imm == 0, f'bad load at {pc}')
        elif op in ST:
            need(imm == 0, f'bad store at {pc}')
        elif op in STI:
            need(s == 0, f'bad immediate store at {pc}')
        elif op in (0xB7, 0xBF) or base in ALU:
            need(d != 10 and off == 0 and (imm == 0 if op & 8 else s == 0), f'bad ALU at {pc}')
        elif base in JCC:
            need(imm == 0 if op & 8 else s == 0, f'bad branch at {pc}')
        elif op == 0x05:
            need((d,s,imm) == (0,0,0), f'bad jump at {pc}')
        elif op == 0x85:
            need((d,s,off) == (0,1,0), f'not a direct local call at {pc}')
        elif op == 0x95:
            need((d,s,off,imm) == (0,0,0,0), f'bad exit at {pc}')
        else:
            raise Unsupported(f'unsupported opcode {op:#x} at {pc}')

    def walk(self, start, leaf):
        # Calls partition the image into regions. No falling into or jumping
        # across a region boundary, no backedges, no indirect control flow.
        end = next((p for p in self.entries if p > start), self.end)
        todo, seen = [start], set()
        while todo:
            pc = todo.pop()
            if pc in seen:
                continue
            need(start <= pc < end and pc in self.instructions, f'control transfer outside function at {pc}')
            seen.add(pc)
            i = self.instructions[pc]
            if leaf:
                need(i.op not in LD and i.op not in ST and i.op not in STI and i.op != 0x85, f'leaf has memory or call at {pc}')
            if i.op == 0x95:
                continue
            if i.op == 5:
                nxt = [pc + 1 + i.off]
            elif i.op & ~8 in JCC:
                nxt = [pc + 1, pc + 1 + i.off]
            else:
                nxt = [pc + i.size]
            todo.extend(nxt)
        self.topological(seen)
        return seen

    def topological(self, nodes):
        # A branch to an earlier return block need not be a loop. Validate
        # graph acyclicity instead of imposing byte-address order.
        edges={}
        indegree=dict.fromkeys(nodes,0)
        for pc in nodes:
            i=self.instructions[pc]
            if i.op==0x95:
                nexts=()
            elif i.op==5:
                nexts=(pc+1+i.off,)
            elif i.op&~8 in JCC:
                nexts=(pc+1,pc+1+i.off)
            else:
                nexts=(pc+i.size,)
            edges[pc]=set(nexts)
            for k in edges[pc]:
                need(k in indegree,'edge outside decoded graph')
                indegree[k]+=1
        heap=[k for k,v in indegree.items() if v==0]
        heapq.heapify(heap)
        result=[]
        while heap:
            pc=heapq.heappop(heap)
            result.append(pc)
            for k in sorted(edges[pc]):
                indegree[k]-=1
                if indegree[k]==0:heapq.heappush(heap,k)
        need(len(result)==len(nodes),'cyclic instruction graph')
        return result


def exact_keys(obj, keys, desc):
    need(isinstance(obj, dict) and set(obj) == set(keys), f'invalid {desc}')


def load_json(path):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            need(k not in result, f'duplicate key {k}')
            result[k] = v
        return result
    return json.loads(Path(path).read_text(), object_pairs_hook=unique)


@dataclass(frozen=True)
class AccountLayout:
    header: int
    data: int
    size: int
    writable: bool


def parse_contract(contract):
    need(isinstance(contract,dict) and type(contract.get('version')) is int and contract['version'] in (1,2), 'contract version')
    version = contract['version']
    exact_keys(contract, ('version', 'account_bytes' if version == 1 else 'accounts', 'instruction_bytes', 'fields', 'properties'), 'contract')
    m = contract['instruction_bytes']
    need(type(m) is int and 0 <= m <= 32768 and m % 8 == 0, 'expected fixed aligned instruction length')
    if version == 1:
        n = contract['account_bytes']
        need(type(n) is int and 0 < n <= 32768 and n % 8 == 0, 'expected fixed aligned ABI')
        declarations = [dict(name='account',bytes=n,writable=True)]
    else:
        declarations = contract['accounts']
        need(isinstance(declarations,list) and 1 <= len(declarations) <= 32, 'expected 1..32 distinct accounts')
    layouts, cursor = {}, 8
    for a in declarations:
        exact_keys(a, ('name','bytes','writable'), 'account declaration')
        name,n,writable = a['name'],a['bytes'],a['writable']
        need(isinstance(name,str) and name.isidentifier() and name not in layouts, 'invalid or duplicate account name')
        need(type(n) is int and 0 <= n <= 32768 and type(writable) is bool, 'invalid account length/access')
        layouts[name] = AccountLayout(cursor,cursor+88,n,writable)
        cursor += 88 + ((n+7)//8)*8 + RESERVE + 8
    fields = contract['fields']
    need(isinstance(fields, dict) and 0 < len(fields) <= 256, 'fields')
    for name, f in fields.items():
        need(isinstance(name,str) and name.isidentifier(), 'field name')
        need(isinstance(f,dict), 'field')
        region = f.get('region')
        need(region in ('before','after','input') or (version == 2 and region == 'meta'), 'field region')
        exact_keys(f, ('region','offset','width','account') if version == 2 and region != 'input' else ('region','offset','width'), 'field')
        offset,width=f['offset'],f['width']
        need(type(offset) is int and type(width) is int and width in (1,2,4,8), 'field type')
        if region == 'input':
            limit = m
        else:
            account = f['account'] if version == 2 else 'account'
            need(isinstance(account,str) and account in layouts, 'unknown field account')
            limit = 80 if region == 'meta' else layouts[account].size
        need(offset >= 0 and offset % width == 0 and offset + width <= limit, 'field outside ABI')
    props = contract['properties']
    need(isinstance(props,list) and 0 < len(props) <= 64, 'properties')
    names = set()
    for p in props:
        exact_keys(p, ('name','terms','op','constant'), 'property')
        name = p['name']
        need(isinstance(name,str) and name and name not in names, 'property name')
        names.add(name)
        need(p['op'] in ('==','<=','>=') and type(p['constant']) is int, 'property operator/constant')
        need(isinstance(p['terms'],dict) and bool(p['terms']), 'empty property')
        for k,v in p['terms'].items():
            need(k in fields and type(v) is int and v != 0 and abs(v) <= WORD, 'property term')
    return layouts,cursor,m


class State:
    def __init__(self, machine):
        self.machine = machine
        self.pc = 0
        self.reg = [None]*11
        self.conditions = []
        self.memory = {}
        self.stack = {}
        self.trace = []
        self.visits = []
        self.reg[1] = Pointer('input', 0)
        self.reg[10] = Pointer('stack', FRAME)
        for r in (0,2,3,4,5,6,7,8,9):
            self.reg[r] = self.fresh(f'initial_r{r}')

    def fork(self):
        other = object.__new__(type(self))
        other.machine = self.machine
        other.pc = self.pc
        other.reg = self.reg.copy()
        other.conditions = self.conditions.copy()
        other.memory = self.memory.copy()
        other.stack = self.stack.copy()
        other.trace = self.trace.copy()
        other.visits = self.visits.copy()
        return other

    def fresh(self, label):
        v = self.machine.fresh(label)
        self.conditions.extend((v >= 0, v < WORD))
        return v

    def initial_cell(self, offset):
        m = self.machine
        if offset in m.fixed:
            return number(m.fixed[offset])
        if offset not in m.initial:
            m.initial[offset] = m.fresh(f'input_word_{offset}')
        v = m.initial[offset]
        self.conditions.extend((v >= 0, v < WORD))
        return v

    def access(self, pointer, width, write=False):
        need(isinstance(pointer, Pointer), 'unresolved pointer')
        o = pointer.offset
        need(o % width == 0, 'unaligned access')
        if pointer.region == 'stack':
            need(0 <= o and o+width <= FRAME, 'outside main stack frame')
            return self.stack
        need(pointer.region == 'input', 'unknown region')
        need(0 <= o and o+width <= self.machine.total, 'input bounds')
        if write:
            need(any(a.writable and a.data <= o and o+width <= a.data+a.size for a in self.machine.layouts.values()), 'write outside declared writable account data')
        return self.memory

    def read(self, p, width, initial=False):
        cells = self.access(p,width)
        offset = p.offset
        base, shift = offset//8*8, (offset%8)*8
        if initial:
            need(p.region == 'input', 'initial stack access')
            v = self.initial_cell(base)
        elif base in cells:
            v = cells[base]
        else:
            need(p.region == 'input', 'uninitialized stack read')
            v = self.initial_cell(base)
        if width == 8:
            return v
        need(v is not None and not isinstance(v, Pointer), 'partial pointer or unresolved read')
        return z3.simplify((v / (1 << shift)) % (1 << (width*8)))

    def write(self, p, width, value):
        cells = self.access(p,width,True)
        base, shift = p.offset//8*8, (p.offset%8)*8
        if isinstance(value, Pointer):
            need(p.region == 'stack' and width == 8, 'pointer escapes stack')
        if width == 8:
            cells[base] = value
            return
        old = self.read(Pointer(p.region,base),8)
        need(old is not None and value is not None and not isinstance(old,Pointer), 'partial pointer or unresolved overwrite')
        size = 1 << (width*8)
        power = 1 << shift
        cells[base] = z3.simplify(old - ((old / power) % size)*power + (value % size)*power)

    def assume(self, condition):
        self.conditions.append(z3.simplify(condition))


class MergedState(State):
    """One overapproximating state per forward CFG node.

    Global definitions are total and acyclic. A fresh Boolean at each join
    existentially chooses an incoming path; the same choice selects reach,
    registers and memory. A real path always has an embedding. Mixed or
    unequal pointer values are unresolved and cannot be dereferenced.
    """
    def fresh(self,label):
        v = self.machine.fresh(label)
        self.machine.definitions.extend((v >= 0, v < WORD))
        return v

    def initial_cell(self,offset):
        m = self.machine
        if offset in m.fixed:
            return number(m.fixed[offset])
        if offset not in m.initial:
            m.initial[offset] = self.fresh(f'input_word_{offset}')
        return m.initial[offset]

    def merge(self,other):
        need(self.pc == other.pc,'merge PC')
        m = self.machine
        m.serial += 1
        choice = z3.Bool(f'join_{self.pc}_{m.serial}')
        def combine(a,b):
            if a is None or b is None:
                return None
            if isinstance(a,Pointer) or isinstance(b,Pointer):
                return a if isinstance(a,Pointer) and isinstance(b,Pointer) and a==b else None
            if z3.eq(a,b):
                return a
            v = self.fresh(f'phi_{self.pc}')
            m.definitions.append(v==z3.If(choice,a,b))
            return v
        reach = z3.Bool(f'reach_{self.pc}_{m.serial}')
        m.definitions.append(reach==z3.If(choice,z3.And(*self.conditions),z3.And(*other.conditions)))
        self.conditions=[reach]
        self.reg=[combine(a,b) for a,b in zip(self.reg,other.reg)]
        memory={}
        for k in self.memory.keys() | other.memory.keys():
            a=self.memory[k] if k in self.memory else self.initial_cell(k)
            b=other.memory[k] if k in other.memory else self.initial_cell(k)
            memory[k]=combine(a,b)
        self.memory=memory
        self.stack={k:combine(self.stack.get(k),other.stack.get(k)) for k in self.stack.keys()|other.stack.keys()}
        # A merged state is not a concrete trace.
        self.trace=[]
        self.visits=[]

def as_word(v):
    need(v is not None and not isinstance(v,Pointer), 'unresolved scalar or pointer used as scalar')
    return v


def ptr_add(p, offset):
    need(isinstance(p,Pointer), 'unresolved base pointer')
    return Pointer(p.region,p.offset+offset)


class Machine:
    def __init__(self,image,contract,max_states=8192,timeout_ms=5000,queries=None):
        self.image, self.contract = image, contract
        self.layouts,self.ixlen_offset,self.m = parse_contract(contract)
        self.ix = self.ixlen_offset+8
        self.total = self.ix+self.m+32
        self.fixed = {0:len(self.layouts),self.ixlen_offset:self.m}
        self.fixed.update({a.header+80:a.size for a in self.layouts.values()})
        self.initial = {}
        self.serial = 0
        self.max_states = max_states
        self.timeout_ms = timeout_ms
        self.abstract_calls, self.abstract_ops = set(), set()
        self.queries = queries
        self.definitions = []

    def fresh(self,label):
        self.serial += 1
        return z3.Int(f'{label}_{self.serial}')

    @staticmethod
    def cmp(op,a,b):
        a,b = as_word(a),as_word(b)
        return {0x15: lambda:a==b,0x25:lambda:a>b,0x35:lambda:a>=b,0x55:lambda:a!=b,0xA5:lambda:a<b,0xB5:lambda:a<=b}[op]()

    def advance(self,state):
        pc = state.pc
        need(pc in self.image.main, f'not a main instruction at {pc}')
        i = self.image.instructions[pc]
        o,d,s = i.op,i.d,i.s
        state.visits.append(pc)
        state.pc += i.size
        if o == 0x95:
            state.assume(as_word(state.reg[0]) == 0)
            return 'exit', []
        if o == 0x18:
            state.reg[d] = number(i.wide)
        elif o == 0xB7:
            state.reg[d] = number(i.imm & MASK)
        elif o == 0xBF:
            state.reg[d] = state.reg[s]
        elif o in LD:
            state.reg[d] = state.read(ptr_add(state.reg[s],i.off),LD[o])
        elif o in ST or o in STI:
            width = ST[o] if o in ST else STI[o]
            value = state.reg[s] if o in ST else number(i.imm & MASK)
            state.write(ptr_add(state.reg[d],i.off),width,value)
        elif o == 0x85:
            target = pc+1+i.imm
            need(target in self.image.leaves, 'unverified local leaf')
            # Runtime restores r6-r10 and return PC. Memory-free code cannot
            # change account or stack memory. Unknown words include ALL returns.
            self.abstract_calls.add(pc)
            for r in self.image.clobbers[target]:
                state.reg[r] = state.fresh(f'call_{pc}_r{r}')
        elif o == 5:
            state.pc += i.off
        elif o & ~8 in JCC:
            rhs = state.reg[s] if o & 8 else number(i.imm & MASK)
            cond = z3.simplify(self.cmp(o & ~8,state.reg[d],rhs))
            if z3.is_true(cond):
                state.pc += i.off
                state.trace.append((pc,True))
            elif z3.is_false(cond):
                state.trace.append((pc,False))
            else:
                branch = state.fork()
                branch.pc += i.off
                branch.assume(cond)
                branch.trace.append((pc,True))
                state.assume(z3.Not(cond))
                state.trace.append((pc,False))
                return 'next',[state,branch]
        elif o & ~8 in ALU:
            rhs = state.reg[s] if o & 8 else number(i.imm & MASK)
            lhs = state.reg[d]
            if isinstance(lhs,Pointer):
                need(o & ~8 in (0x07,0x17), 'unsupported pointer operation')
                delta = z3.simplify(as_word(rhs))
                need(z3.is_int_value(delta), 'nonconstant pointer arithmetic')
                delta = delta.as_long()
                if delta >= WORD//2:
                    delta -= WORD
                if o & ~8 == 0x17:
                    delta = -delta
                state.reg[d] = ptr_add(lhs,delta)
                # Only represent addresses within a single VM region. This
                # also excludes pointer wraparound and integer address tricks.
                limit = FRAME if lhs.region == 'stack' else self.total
                need(0 <= state.reg[d].offset <= limit, 'pointer arithmetic outside region')
            else:
                a,b = as_word(lhs),as_word(rhs)
                if o & ~8 == 0x07:
                    raw = a+b
                    state.reg[d] = z3.simplify(z3.If(raw >= WORD,raw-WORD,raw))
                elif o & ~8 == 0x17:
                    raw = a-b
                    state.reg[d] = z3.simplify(z3.If(raw < 0,raw+WORD,raw))
                elif o & ~8 == 0x57 and z3.is_int_value(a) and z3.is_int_value(b):
                    # Exact constant bitwise AND, including alignment masks
                    # on lengths loaded from the fixed ABI.
                    state.reg[d] = number(a.as_long() & b.as_long())
                else:
                    # Sound overapproximation: a successful arithmetic result
                    # is a u64 even when division/shift can trap. No invented
                    # identities or optimistic multiplication assumptions.
                    self.abstract_ops.add(pc)
                    state.reg[d] = state.fresh(f'alu_{pc}')
        else:
            raise Unsupported(f'unhandled opcode {o:#x}')
        return 'next',[state]

    def field_values(self,state):
        result = {}
        for name,f in self.contract['fields'].items():
            if f['region'] == 'input':
                base = self.ix
            else:
                layout = self.layouts[f.get('account','account')]
                base = layout.header if f['region'] == 'meta' else layout.data
            off = base + f['offset']
            result[name] = as_word(state.read(Pointer('input',off),f['width'],initial=f['region']!='after'))
        return result

    def record_unsat(self,solver,terminal,property_name,trace):
        if self.queries is not None:
            smt2 = solver.to_smt2()
            self.queries.append(dict(terminal=terminal,property=property_name,trace=trace.copy(),smt2=smt2,sha256=digest(smt2.encode()),expected="unsat"))

    def prove(self):
        todo = [State(self)]
        terminal = reachable = splits = constant_failures = infeasible = 0
        main_visited = set()
        details = {p['name']:{'unsat_paths':0} for p in self.contract['properties']}
        for _ in range(self.max_states * len(self.image.main)):
            if not todo:
                break
            s = todo.pop()
            kind,children = self.advance(s)
            if kind != 'exit':
                if len(children)>1:
                    splits += 1
                    need(splits < self.max_states,'path limit')
                todo.extend(children)
                continue
            terminal += 1
            main_visited.update(s.visits)
            # Constant nonzero return means a failed transaction; no claim.
            if any(z3.is_false(c) for c in s.conditions):
                constant_failures += 1
                continue
            values = self.field_values(s)
            solver = z3.Solver()
            solver.set(timeout=self.timeout_ms)
            solver.add(*s.conditions)
            feasible = solver.check()
            if feasible == z3.unknown:
                return {'status':'unknown','reason':solver.reason_unknown(),'path':s.trace}
            if feasible == z3.unsat:
                infeasible += 1
                self.record_unsat(solver,terminal,"infeasible success",s.trace)
                continue
            reachable += 1
            for p in self.contract['properties']:
                total = z3.Sum([values[k]*coef for k,coef in p['terms'].items()])
                goal = {'==':lambda:total==p['constant'],'<=':lambda:total<=p['constant'],'>=':lambda:total>=p['constant']}[p['op']]()
                solver.push()
                solver.add(z3.Not(goal))
                verdict = solver.check()
                if verdict == z3.unknown:
                    return {'status':'unknown','reason':solver.reason_unknown(),'property':p['name'],'path':s.trace}
                if verdict == z3.sat:
                    model = solver.model()
                    return {'status':'abstract_counterexample','property':p['name'],'path':s.trace,'fields':{k:str(model.eval(v,model_completion=True)) for k,v in values.items()},'is_vm_witness':False}
                self.record_unsat(solver,terminal,p['name'],s.trace)
                solver.pop()
                details[p['name']]['unsat_paths'] += 1
        need(not todo,'execution exploration limit')
        need(reachable > 0,'no satisfiable abstract success path; vacuous')
        return {'status':'proved_in_model','terminal_paths':terminal,'abstract_success_paths':reachable,'explored_main_instructions':len(main_visited),
                'static_main_instructions':len(self.image.main),'constant_failed_paths':constant_failures,'infeasible_success_paths':infeasible,'properties':details,
                'leaf_frame_checks':{str(k):{'instructions':len(v),'volatile_written':self.image.clobbers[k]} for k,v in self.image.leaves.items()},
                'abstract_call_sites':sorted(self.abstract_calls),'abstract_alu_sites':sorted(self.abstract_ops)}

    def prove_merged(self):
        # Image.walk has already established that the main CFG is acyclic.
        pending={0:MergedState(self)}
        visited=set()
        terminal=0
        success=[]
        joins=0
        for pc in self.image.order:
            if pc not in pending:
                continue
            s=pending.pop(pc)
            visited.add(pc)
            kind,children=self.advance(s)
            if kind=='exit':
                terminal+=1
                if not any(z3.is_false(c) for c in s.conditions):
                    success.append((pc,s))
                continue
            for child in children:
                if child.pc in pending:
                    pending[child.pc].merge(child)
                    joins+=1
                    need(joins < self.max_states,'join limit')
                else:
                    pending[child.pc]=child
        need(not pending,'unprocessed merged states')
        need(success,'no abstract success exit; vacuous')
        # Field extraction may allocate additional initial symbols.
        exits=[(pc,s,self.field_values(s)) for pc,s in success]
        solver=z3.Solver()
        solver.set(timeout=self.timeout_ms)
        solver.add(*self.definitions)
        details={p['name']:{'unsat_exits':0} for p in self.contract['properties']}
        feasible_exits=infeasible_exits=0
        for pc,s,values in exits:
            solver.push()
            solver.add(*s.conditions)
            feasible=solver.check()
            if feasible==z3.unknown:
                return dict(status='unknown',reason=solver.reason_unknown(),exit=pc)
            if feasible==z3.unsat:
                infeasible_exits+=1
                self.record_unsat(solver,pc,'infeasible success',[])
                solver.pop()
                continue
            feasible_exits+=1
            for p in self.contract['properties']:
                value=z3.Sum([values[k]*coef for k,coef in p['terms'].items()])
                goal={'==':lambda:value==p['constant'],'<=':lambda:value<=p['constant'],'>=':lambda:value>=p['constant']}[p['op']]()
                solver.push()
                solver.add(z3.Not(goal))
                verdict=solver.check()
                if verdict==z3.unknown:
                    return dict(status='unknown',reason=solver.reason_unknown(),property=p['name'],exit=pc)
                if verdict==z3.sat:
                    model=solver.model()
                    return dict(status='abstract_counterexample',property=p['name'],exit=pc,fields={k:str(model.eval(v,model_completion=True)) for k,v in values.items()},is_vm_witness=False)
                self.record_unsat(solver,pc,p['name'],[])
                details[p['name']]['unsat_exits']+=1
                solver.pop()
            solver.pop()
        need(feasible_exits>0,'no satisfiable abstract success exit; vacuous')
        return dict(status='proved_in_model',strategy='acyclic relational joins',merged_joins=joins,
                    terminal_exits=terminal,abstract_success_exits=feasible_exits,infeasible_success_exits=infeasible_exits,explored_main_instructions=len(visited),
                    static_main_instructions=len(self.image.main),properties=details,
                    leaf_frame_checks={str(k):{'instructions':len(v),'volatile_written':self.image.clobbers[k]} for k,v in self.image.leaves.items()},
                    abstract_call_sites=sorted(self.abstract_calls),abstract_alu_sites=sorted(self.abstract_ops))


def verify(raw,contract,timeout_ms=5000,max_states=8192,queries=None,merged=False):
    raw = bytes(raw)
    identity = {'elf_sha256':digest(raw),'elf_bytes':len(raw),'contract_sha256':digest(json.dumps(contract,sort_keys=True,separators=(',',':')).encode()),'solver':z3.get_version_string(),'scope':('fixed distinct multi-account ABI; successful commits; arbitrary pure leaf/other arithmetic results' if isinstance(contract,dict) and contract.get('version') == 2 else 'fixed single-account ABI; successful commits; arbitrary pure leaf/other arithmetic results')}
    try:
        machine = Machine(Image(raw),contract,max_states,timeout_ms,queries)
        report = machine.prove_merged() if merged else machine.prove()
    except Unsupported as e:
        report = {'status':'unsupported','reason':str(e)}
    return {**identity,**report}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('elf',type=Path)
    p.add_argument('contract',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--queries',type=Path,help='optional new gzip JSON of negated SMT queries, not a proof object')
    p.add_argument('--merged',action='store_true',help='forward acyclic relational joins')
    p.add_argument('--timeout-ms',type=int,default=5000)
    a = p.parse_args()
    queries = [] if a.queries else None
    try:
        result = verify(a.elf.read_bytes(),load_json(a.contract),queries=queries,merged=a.merged,timeout_ms=a.timeout_ms)
    except Unsupported as e:
        result = {'status':'unsupported','reason':str(e)}
    report = json.dumps(result,indent=2,sort_keys=True)+'\n'
    if a.out:
        with a.out.open('x') as f:
            f.write(report)
    if a.queries and result['status']=='proved_in_model':
        with gzip.open(a.queries,'xt') as f:
            json.dump(dict(report=result,queries=queries),f,separators=(',',':'))
    print(report,end='')
    raise SystemExit(0 if result['status']=='proved_in_model' else 1)


if __name__ == '__main__':
    main()
