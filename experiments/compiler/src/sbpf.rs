pub(crate) mod accounts;
mod model;
use super::*;
type Id = usize;
#[derive(Debug)]
enum Op {
    Memory,
    Effect(Id, usize),
    Read(Id, usize, bool),
    Param,
    Pick(Id, Vec<Id>),
    Input(usize),
    Original(usize),
    Literal(u64),
    Binary(String, Id, Id),
    Guard(String, Id, Id),
}
#[derive(Debug)]
enum Term {
    Jump(usize, Vec<Id>),
    Branch(String, Id, Id, usize, usize),
    Return(Vec<Id>),
}
#[derive(Debug, Default)]
struct Block {
    params: Vec<Id>,
    defs: Vec<Id>,
    term: Option<Term>,
}
#[derive(Debug)]
struct Ir {
    blocks: Vec<Block>,
    current: usize,
    ops: Vec<Op>,
    state: Vec<Id>,
}
impl Ir {
    fn push(&mut self, op: Op) -> R<Id> {
        let i = self.ops.len();
        if i >= 512 {
            return Err("frame exceeds 512 slots".into());
        }
        if matches!(op, Op::Param) {
            self.blocks[self.current].params.push(i)
        } else {
            self.blocks[self.current].defs.push(i)
        }
        self.ops.push(op);
        Ok(i)
    }
    fn lower(&mut self, e: &E) -> R<Id> {
        match e {
            E::Index(index, values) => {
                let idx = self.lower(index)?;
                let ids = values
                    .iter()
                    .map(|v| self.lower(v))
                    .collect::<R<Vec<_>>>()?;
                self.push(Op::Pick(idx, ids))
            }
            E::Input(i) => self.push(Op::Input(*i)),
            E::Num(v) => self.push(Op::Literal(*v)),
            E::Field(i, old) => Ok(if *old { *i } else { self.state[*i] }),
            E::Bin(op, l, r) => {
                let a = self.lower(l)?;
                let b = self.lower(r)?;
                self.push(Op::Binary(op.clone(), a, b))
            }
        }
    }
    fn guard(&mut self, (l, op, r): &Pred) -> R<()> {
        let a = self.lower(l)?;
        let b = self.lower(r)?;
        self.push(Op::Guard(op.clone(), a, b))?;
        Ok(())
    }
}
#[derive(Default)]
struct Code {
    words: Vec<[u8; 8]>,
    fail: Vec<(usize, i32)>,
}
fn slot(i: Id) -> i16 {
    -8 * (i as i16 + 1)
}
impl Code {
    fn emit(&mut self, op: u8, regs: u8, off: i16, k: i32) {
        let mut w = [op, regs, 0, 0, 0, 0, 0, 0];
        w[2..4].copy_from_slice(&off.to_le_bytes());
        w[4..].copy_from_slice(&k.to_le_bytes());
        self.words.push(w)
    }
    fn reject(&mut self, op: u8, regs: u8, k: i32) {
        self.reject_as(op, regs, k, 1)
    }
    fn reject_as(&mut self, op: u8, regs: u8, k: i32, code: i32) {
        self.fail.push((self.words.len(), code));
        self.emit(op, regs, 0, k)
    }
    fn finish(mut self) -> R<Vec<u8>> {
        self.emit(0xb7, 0, 0, 0);
        self.emit(0x95, 0, 0, 0);
        let mut exits = std::collections::BTreeMap::new();
        for code in std::iter::once(1).chain(self.fail.iter().map(|f| f.1)) {
            exits.insert(code, 0);
        }
        for (code, target) in &mut exits {
            *target = self.words.len();
            self.emit(0xb7, 0, 0, *code);
            self.emit(0x95, 0, 0, 0);
        }
        if self.words.len() > 32000 {
            return Err("instruction limit".into());
        }
        for (i, code) in self.fail {
            let bad = exits[&code];
            self.words[i][2..4].copy_from_slice(&((bad - i - 1) as i16).to_le_bytes())
        }
        let mut elf = vec![0u8; 120];
        elf[..7].copy_from_slice(b"\x7fELF\x02\x01\x01");
        let entry = 1u64 << 32;
        let size = self.words.len() as u64 * 8;
        for (off, v) in [(16, 3u16), (18, 247), (52, 64), (54, 56), (56, 1)] {
            elf[off..off + 2].copy_from_slice(&v.to_le_bytes())
        }
        for (off, v) in [(20, 1u32), (48, 3), (64, 1), (68, 1)] {
            elf[off..off + 4].copy_from_slice(&v.to_le_bytes())
        }
        for (off, v) in [
            (24, entry),
            (32, 64),
            (72, 120),
            (80, entry),
            (88, entry),
            (96, size),
            (104, size),
            (112, 8),
        ] {
            elf[off..off + 8].copy_from_slice(&v.to_le_bytes())
        }
        elf.extend(self.words.into_iter().flatten());
        Ok(elf)
    }
    fn binary(&mut self, op: &str) {
        match op {
            "+" => {
                self.emit(0x0f, 0x32, 0, 0);
                self.reject(0xad, 0x32, 0)
            }
            "-" => {
                self.reject(0xad, 0x32, 0);
                self.emit(0x1f, 0x32, 0, 0)
            }
            "*" => {
                self.emit(0x15, 3, 3, 0);
                self.emit(0xb7, 4, 0, -1);
                self.emit(0x3f, 0x34, 0, 0);
                self.reject(0x2d, 0x42, 0);
                self.emit(0x2f, 0x32, 0, 0)
            }
            "/" | "%" => {
                self.reject(0x15, 3, 0);
                self.emit(if op == "/" { 0x3f } else { 0x9f }, 0x32, 0, 0)
            }
            "<<" | ">>" => {
                self.reject(0x35, 3, 64);
                self.emit(if op == "<<" { 0x6f } else { 0x7f }, 0x32, 0, 0)
            }
            _ => self.emit(
                match op {
                    "&" => 0x5f,
                    "|" => 0x4f,
                    "^" => 0xaf,
                    _ => unreachable!(),
                },
                0x32,
                0,
                0,
            ),
        }
    }
}
impl Ir {
    fn new_block(&mut self) -> usize {
        let id = self.blocks.len();
        self.blocks.push(Block::default());
        id
    }
    fn terminate(&mut self, term: Term) {
        self.blocks[self.current].term = Some(term);
    }
    fn branch(&mut self, (l, o, r): &Pred, yes: usize, no: usize) -> R<()> {
        let a = self.lower(l)?;
        let b = self.lower(r)?;
        self.terminate(Term::Branch(o.clone(), a, b, yes, no));
        Ok(())
    }
    fn params(&mut self, count: usize) -> R<()> {
        self.state = (0..count).map(|_| self.push(Op::Param)).collect::<R<_>>()?;
        Ok(())
    }
    fn jump(&mut self, target: usize) {
        self.terminate(Term::Jump(target, self.state.clone()))
    }
    fn statements(&mut self, body: &[St]) -> R<()> {
        for st in body {
            match st {
                St::Bind(e) => {
                    let id = self.lower(e)?;
                    self.state.push(id)
                }
                St::Leave(size) => self.state.truncate(*size),
                St::Set(j, e, max) => {
                    let v = self.lower(e)?;
                    if *max < u64::MAX {
                        let bound = self.push(Op::Literal(*max))?;
                        self.push(Op::Guard("<=".into(), v, bound))?;
                    }
                    self.state[*j] = v
                }
                St::Check(q) => self.guard(q)?,
                St::If(q, t, f) => {
                    let yes = self.new_block();
                    let no = self.new_block();
                    self.branch(q, yes, no)?;
                    let before = self.state.clone();
                    self.current = yes;
                    self.statements(t)?;
                    let a = self.current;
                    let av = self.state.clone();
                    self.current = no;
                    self.state = before;
                    self.statements(f)?;
                    let join = self.new_block();
                    self.jump(join);
                    self.blocks[a].term = Some(Term::Jump(join, av));
                    self.current = join;
                    self.params(self.state.len())?;
                }
                St::Loop(q, limit, stmts) => {
                    let head = self.new_block();
                    let body = self.new_block();
                    let exit = self.new_block();
                    let j = self.state.len();
                    let zero = self.push(Op::Literal(0))?;
                    self.state.push(zero);
                    self.jump(head);
                    self.current = head;
                    self.params(j + 1)?;
                    let at_head = self.state.clone();
                    self.branch(q, body, exit)?;
                    self.current = body;
                    let bound = self.push(Op::Literal(*limit))?;
                    self.push(Op::Guard("<".into(), self.state[j], bound))?;
                    self.statements(stmts)?;
                    let one = self.push(Op::Literal(1))?;
                    self.state[j] = self.push(Op::Binary("+".into(), self.state[j], one))?;
                    self.jump(head);
                    self.current = exit;
                    self.state = at_head;
                    self.state.pop();
                }
            }
        }
        Ok(())
    }
}
fn inverse(o: &str) -> u8 {
    match o {
        "==" => 0x5d,
        "!=" => 0x1d,
        "<" => 0x3d,
        ">" => 0xbd,
        "<=" => 0x2d,
        ">=" => 0xad,
        _ => unreachable!(),
    }
}
impl Width {
    fn load(self) -> u8 {
        match self {
            Self::U8 => 0x71,
            Self::U16 => 0x69,
            Self::U32 => 0x61,
            Self::U64 => 0x79,
        }
    }
    fn store(self) -> u8 {
        match self {
            Self::U8 => 0x73,
            Self::U16 => 0x6b,
            Self::U32 => 0x63,
            Self::U64 => 0x7b,
        }
    }
}
impl Program {
    fn graph(&self) -> R<Ir> {
        let mut ir = Ir {
            blocks: vec![Block::default()],
            current: 0,
            ops: vec![],
            state: (0..self.fields.slots.len()).collect(),
        };
        for i in 0..self.fields.slots.len() {
            ir.push(Op::Original(i))?;
        }
        ir.statements(&self.body)?;
        for q in &self.post {
            ir.guard(q)?
        }
        ir.state.truncate(self.fields.slots.len());
        ir.terminate(Term::Return(ir.state.clone()));
        ir.validate()?;
        Ok(ir)
    }
    pub fn dump_ir(&self) -> R<String> {
        Ok(format!("{:#?}", self.graph()?))
    }
    pub fn compile(&self) -> R<Vec<u8>> {
        let ir = self.graph()?;
        let mut c = Code::default();
        if let Some(init) = &self.init {
            c.initializer(init, &self.fields, self.trailing)
        }
        let last = self.regions.last().unwrap();
        let input = last.base + 10336 + ((last.len + 7) & !7) + 8;
        let n = self.inputs.size;
        c.check_word(1, 0, self.regions.len() as i32);
        for region in &self.regions {
            let b = region.base;
            c.check_byte(1, b, 255);
            if !self.anchor_errors {
                c.check_byte(1, b + if region.signer { 1 } else { 2 }, 1);
            }
            if !self.trailing {
                c.check_word(1, b + 80, region.len.into());
            }
        }
        if self.trailing {
            // r9 points to instruction data and r7 to the program id.
            c.emit(0x79, 0x12, 88, 0);
            if !self.anchor_errors {
                c.reject(0xa5, 2, last.len.into());
            }
            c.reject(0x25, 2, 10485760);
            c.emit(7, 2, 0, 7);
            c.emit(0x57, 2, 0, -8);
            c.emit(0xbf, 0x19, 0, 0);
            c.emit(7, 9, 0, 10352);
            c.emit(0x0f, 0x29, 0, 0);
            c.emit(0x79, 0x92, -8, 0);
            if self.anchor_errors {
                c.reject_as(0xa5, 2, 8, 100);
                for (i, byte) in self.inputs.prefix.iter().enumerate() {
                    c.emit(0x71, 0x93, i as i16, 0);
                    c.reject_as(0x55, 3, *byte as i32, 101);
                }
                c.reject_as(0xa5, 2, n.into(), 102);
            } else {
                c.reject(0xa5, 2, n.into());
            }
            c.reject(0x25, 2, 10485760);
            c.emit(0xbf, 0x97, 0, 0);
            c.emit(0x0f, 0x27, 0, 0);
        } else {
            c.check_word(1, input - 8, n.into());
        }
        let (input_reg, input_off) = if self.trailing { (9, 0) } else { (1, input) };
        for region in &self.regions {
            if !region.signer {
                for j in [0, 8, 16, 24] {
                    c.emit(0x79, 0x12, region.base + 40 + j, 0);
                    if self.trailing {
                        c.emit(0x79, 0x73, j, 0)
                    } else {
                        c.emit(0x79, 0x13, input + n + j, 0)
                    }
                    c.reject_as(0x5d, 0x32, 0, if self.anchor_errors { 3007 } else { 1 })
                }
            }
        }
        let address = |idx: usize| {
            self.regions
                .iter()
                .rev()
                .find(|r| !r.signer && r.start <= idx)
                .unwrap()
                .base
                + 88
                + self.fields.slots[idx].offset
        };
        if self.anchor_errors {
            // Account deserialization precedes the writable constraint.
            c.emit(0x79, 0x12, 88, 0);
            c.reject_as(0xa5, 2, 8, 3001);
            for (i, byte) in self.fields.prefix.iter().enumerate() {
                c.emit(0x71, 0x13, 96 + i as i16, 0);
                c.reject_as(0x55, 3, *byte as i32, 3002);
            }
            c.reject_as(0xa5, 2, last.len.into(), 3003);
            c.emit(0x71, 0x12, 10, 0);
            c.reject_as(0x55, 2, 1, 2000);
        } else {
            for (reg, base, layout) in [(input_reg, input_off, &self.inputs), (1, 96, &self.fields)]
            {
                for (i, &byte) in layout.prefix.iter().enumerate() {
                    c.emit(0x71, (reg << 4) | 2, base + i as i16, 0);
                    c.reject(0x55, 2, byte.into());
                }
            }
        }
        if let Some(init) = &self.init
            && !init.seed.is_empty()
        {
            c.check_address(&init.seed, input + n, self.trailing)
        }
        let mut labels = vec![0; ir.blocks.len()];
        let mut fixups = vec![];
        let mut returns = vec![];
        for (idx, block) in ir.blocks.iter().enumerate() {
            labels[idx] = c.words.len();
            for &id in &block.defs {
                let op = &ir.ops[id];
                match op {
                    Op::Param | Op::Memory | Op::Effect(..) | Op::Read(..) => unreachable!(),
                    Op::Pick(index, values) => {
                        c.emit(0x79, 0xa3, slot(*index), 0);
                        c.reject(0x35, 3, values.len() as i32);
                        for (j, v) in values.iter().enumerate() {
                            c.emit(0x55, 3, 1, j as i32);
                            c.emit(0x79, 0xa2, slot(*v), 0);
                        }
                    }

                    Op::Input(j) => {
                        let f = &self.inputs.slots[*j];
                        c.emit(
                            f.width.load(),
                            (input_reg << 4) | 2,
                            input_off + f.offset,
                            0,
                        )
                    }
                    Op::Original(j) => {
                        let f = &self.fields.slots[*j];
                        c.emit(f.width.load(), 0x12, address(*j), 0)
                    }
                    Op::Literal(x) => {
                        c.emit(0xb7, 2, 0, (x >> 32) as i32);
                        for shift in [16, 0] {
                            c.emit(0x67, 2, 0, 16);
                            c.emit(0x47, 2, 0, ((x >> shift) & 65535) as i32)
                        }
                    }
                    Op::Binary(o, a, b) | Op::Guard(o, a, b) => {
                        c.emit(0x79, 0xa2, slot(*a), 0);
                        c.emit(0x79, 0xa3, slot(*b), 0);
                        if matches!(op, Op::Guard(..)) {
                            c.reject(inverse(o), 0x32, 0);
                            continue;
                        }
                        c.binary(o)
                    }
                }
                c.emit(0x7b, 0x2a, slot(id), 0)
            }
            match block.term.as_ref().ok_or("missing terminator")? {
                Term::Branch(o, a, b, t, f) => {
                    c.emit(0x79, 0xa2, slot(*a), 0);
                    c.emit(0x79, 0xa3, slot(*b), 0);
                    fixups.push((c.words.len(), *f));
                    c.emit(inverse(o), 0x32, 0, 0);
                    fixups.push((c.words.len(), *t));
                    c.emit(5, 0, 0, 0);
                }
                Term::Jump(target, args) => {
                    // Parallel copies through scratch slots preserve cycles on backedges.
                    if ir.ops.len() + args.len() > 512 {
                        return Err("phi scratch exceeds frame".into());
                    }
                    for (i, a) in args.iter().enumerate() {
                        c.emit(0x79, 0xa2, slot(*a), 0);
                        c.emit(0x7b, 0x2a, slot(ir.ops.len() + i), 0);
                    }
                    for (i, dst) in ir.blocks[*target].params.iter().enumerate() {
                        c.emit(0x79, 0xa2, slot(ir.ops.len() + i), 0);
                        c.emit(0x7b, 0x2a, slot(*dst), 0)
                    }
                    fixups.push((c.words.len(), *target));
                    c.emit(5, 0, 0, 0);
                }
                Term::Return(values) => {
                    for (j, &id) in values.iter().enumerate() {
                        if j != id {
                            c.emit(0x79, 0xa2, slot(id), 0);
                            let f = &self.fields.slots[j];
                            c.emit(f.width.store(), 0x21, address(j), 0)
                        }
                    }
                    if idx + 1 != ir.blocks.len() {
                        returns.push(c.words.len());
                        c.emit(5, 0, 0, 0)
                    }
                }
            }
        }
        let end = c.words.len();
        for (pc, dest) in fixups
            .into_iter()
            .map(|(pc, b)| (pc, labels[b]))
            .chain(returns.into_iter().map(|pc| (pc, end)))
        {
            let delta = i16::try_from(dest as isize - pc as isize - 1)
                .map_err(|_| "branch out of range")?;
            c.words[pc][2..4].copy_from_slice(&delta.to_le_bytes());
        }
        c.finish()
    }
}

impl Ir {
    fn validate(&self) -> R<()> {
        use std::collections::BTreeSet;
        let n = self.blocks.len();
        let mut preds = vec![Vec::new(); n];
        let mut defs = vec![None; self.ops.len()];
        let mut uses = vec![];
        for (b, block) in self.blocks.iter().enumerate() {
            let mut edge = |t: usize, arity: usize| -> R<()> {
                if t == 0 || t >= n || self.blocks[t].params.len() != arity {
                    return Err("invalid CFG edge or phi arity".into());
                }
                preds[t].push(b);
                Ok(())
            };
            for (pos, &v) in block.params.iter().chain(&block.defs).enumerate() {
                if v >= defs.len() || defs[v].replace((b, pos)).is_some() {
                    return Err("invalid SSA definition".into());
                }
                if matches!(self.ops[v], Op::Param) != (pos < block.params.len()) {
                    return Err("misplaced block parameter".into());
                }
                if let Op::Effect(m, _) | Op::Read(m, ..) = self.ops[v] {
                    uses.push((b, pos, m))
                }
                if let Op::Pick(index, values) = &self.ops[v] {
                    if values.is_empty() || values.len() > 64 {
                        return Err("invalid selection size".into());
                    }
                    uses.push((b, pos, *index));
                    uses.extend(values.iter().map(|&x| (b, pos, x)));
                }
                if let Op::Binary(_, x, y) | Op::Guard(_, x, y) = self.ops[v] {
                    uses.extend([(b, pos, x), (b, pos, y)])
                }
            }
            let mut use_args = |args: &[Id]| uses.extend(args.iter().map(|&v| (b, usize::MAX, v)));
            match block.term.as_ref().ok_or("unterminated block")? {
                Term::Jump(t, args) => {
                    edge(*t, args.len())?;
                    use_args(args)
                }
                Term::Branch(_, x, y, t, f) => {
                    edge(*t, 0)?;
                    edge(*f, 0)?;
                    use_args(&[*x, *y])
                }
                Term::Return(args) => use_args(args),
            }
        }
        if defs.contains(&None) {
            return Err("missing SSA definition".into());
        }
        let mut live = vec![false; n];
        live[0] = true;
        loop {
            let mut changed = false;
            for b in 1..n {
                if !live[b] && preds[b].iter().any(|&i| live[i]) {
                    live[b] = true;
                    changed = true
                }
            }
            if !changed {
                break;
            }
        }
        if live.contains(&false) {
            return Err("unreachable CFG block".into());
        }
        let mut dom = vec![(0..n).collect::<BTreeSet<_>>(); n];
        dom[0] = BTreeSet::from([0]);
        loop {
            let mut changed = false;
            for b in 1..n {
                let mut next = dom[preds[b][0]].clone();
                for &p in &preds[b][1..] {
                    next.retain(|x| dom[p].contains(x))
                }
                next.insert(b);
                if next != dom[b] {
                    dom[b] = next;
                    changed = true
                }
            }
            if !changed {
                break;
            }
        }
        for (b, pos, v) in uses {
            let &(d, at) = defs
                .get(v)
                .and_then(Option::as_ref)
                .ok_or("undefined SSA operand")?;
            if matches!(self.ops[v], Op::Guard(..)) || !dom[b].contains(&d) || (b == d && at >= pos)
            {
                return Err("invalid or non-dominating SSA use".into());
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn branch() -> Ir {
        parse("program p\ninput x:u64\naccount a mut owned y:u64\nif x > 0\na.y = 9\nend\naccept")
            .unwrap()
            .graph()
            .unwrap()
    }
    #[test]
    fn invalid_phi() {
        let mut g = branch();
        g.blocks[1].term = Some(Term::Jump(3, vec![]));
        assert!(g.validate().is_err());
    }
    #[test]
    fn non_dominating_value() {
        let mut g = branch();
        let v = g.blocks[1].defs[0];
        g.blocks[2].term = Some(Term::Jump(3, vec![v]));
        assert!(g.validate().is_err());
    }
    #[test]
    fn duplicate_def() {
        let mut g = branch();
        g.blocks[1].defs.push(0);
        assert!(g.validate().is_err());
    }
}
