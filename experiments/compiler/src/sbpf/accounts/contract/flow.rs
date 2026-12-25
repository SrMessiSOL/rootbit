use super::*;
pub(super) struct Graph(Ir);
impl Graph {
    pub(super) fn lower(h: &Handler) -> R<Self> {
        let mut g = Ir {
            blocks: vec![Block::default()],
            ops: vec![],
            current: 0,
            state: vec![],
        };
        let initial = g.push(Op::Memory)?;
        let mut cursor = 0;
        let last = Self::sequence(&mut g, h, &mut cursor, initial, 0)?;
        if cursor != h.nodes.len() {
            return Err("unexpected else or end".into());
        }
        g.terminate(Term::Return(vec![last]));
        g.validate()?;
        Ok(Self(g))
    }
    fn sequence(g: &mut Ir, h: &Handler, i: &mut usize, mut m: Id, depth: usize) -> R<Id> {
        if depth > 24 {
            return Err("conditional nesting limit".into());
        }
        while let Some(effect) = h.nodes.get(*i) {
            match effect {
                Effect::Else | Effect::End => break,
                Effect::If(_, cmp, _) => {
                    let l = g.push(Op::Read(m, *i, false))?;
                    let r = g.push(Op::Read(m, *i, true))?;
                    let yes = g.new_block();
                    let no = g.new_block();
                    g.terminate(Term::Branch(cmp.to_string(), l, r, yes, no));
                    *i += 1;
                    g.current = yes;
                    let left = Self::sequence(g, h, i, m, depth + 1)?;
                    let tail = g.current;
                    g.current = no;
                    let right = if matches!(h.nodes.get(*i), Some(Effect::Else)) {
                        *i += 1;
                        Self::sequence(g, h, i, m, depth + 1)?
                    } else {
                        m
                    };
                    if !matches!(h.nodes.get(*i), Some(Effect::End)) {
                        return Err("missing conditional end".into());
                    }
                    let join = g.new_block();
                    g.blocks[tail].term = Some(Term::Jump(join, vec![left]));
                    g.terminate(Term::Jump(join, vec![right]));
                    g.current = join;
                    m = g.push(Op::Param)?;
                }
                _ => m = g.push(Op::Effect(m, *i))?,
            }
            *i += 1;
        }
        Ok(m)
    }
    pub(super) fn emit(&self, h: &Handler, scope: Scope, c: &mut Code) -> R<()> {
        let g = &self.0;
        let mut entries = vec![None; g.blocks.len()];
        entries[0] = Some((scope, 0));
        let mut labels = vec![0; g.blocks.len()];
        let mut fix = vec![];
        for (b, block) in g.blocks.iter().enumerate() {
            labels[b] = c.words.len();
            let (mut scope, mut memory) = entries[b].take().ok_or("missing entry state")?;
            for &id in &block.defs {
                match g.ops[id] {
                    Op::Memory if id == 0 => (),
                    Op::Effect(prev, k) if prev == memory => {
                        scope
                            .action(c, &h.nodes[k])
                            .map_err(|e| format!("effect {k}: {e}"))?;
                        memory = id;
                    }
                    Op::Read(prev, k, right) if prev == memory && !scope.closed => {
                        let Effect::If(l, _, r) = h.nodes[k] else {
                            return Err("bad predicate".into());
                        };
                        let offset = if right { OTHER } else { RAW };
                        let n = scope.pack(c, offset, 8, &[if right { r } else { l }])?;
                        if n != 8 {
                            return Err("branch operands must be 8 bytes".into());
                        }
                    }
                    _ => return Err("invalid memory dependency".into()),
                }
            }
            let mut edge = |c: &mut Code, target: usize, op: u8, reg: u8| -> R<()> {
                if target <= b {
                    return Err("contract backedge unsupported".into());
                }
                let successor = g.blocks[target].params.first().copied().unwrap_or(memory);
                if let Some((other, token)) = &entries[target] {
                    if other != &scope || *token != successor {
                        return Err("incompatible account state at join".into());
                    }
                } else {
                    entries[target] = Some((scope.clone(), successor))
                }
                fix.push((c.words.len(), target));
                c.emit(op, reg, 0, 0);
                Ok(())
            };
            match block.term.as_ref().ok_or("unterminated handler")? {
                Term::Jump(t, args) if args == &[memory] => edge(c, *t, 5, 0)?,
                Term::Branch(cmp, l, r, yes, no) if block.defs.ends_with(&[*l, *r]) => {
                    c.emit(0x79, 0xa2, RAW, 0);
                    c.emit(0x79, 0xa3, OTHER, 0);
                    edge(c, *no, inverse(cmp), 0x32)?;
                    edge(c, *yes, 5, 0)?
                }
                Term::Return(args) if args == &[memory] && b + 1 == g.blocks.len() => (),
                _ => return Err("stale state at terminator".into()),
            }
        }
        for (at, target) in fix {
            let delta = i16::try_from(labels[target] - at - 1).map_err(|_| "branch range")?;
            c.words[at][2..4].copy_from_slice(&delta.to_le_bytes());
        }
        Ok(())
    }
    pub(super) fn dump(&self, h: &Handler, blocks: bool) -> R<String> {
        let mut text = String::new();
        for (b, block) in self.0.blocks.iter().enumerate() {
            if blocks {
                text += &format!("block {b}");
                for param in &block.params {
                    text += &format!(" m{param}")
                }
                text += "\n";
            }
            for &v in &block.defs {
                match self.0.ops[v] {
                    Op::Effect(prev, k) => {
                        text += &format!("m{prev} m{v} {}\n", h.nodes[k].record());
                        if let Effect::Loop(_, _, body) | Effect::While(_, _, _, _, body) =
                            &h.nodes[k]
                        {
                            let nested = Handler {
                                tag: "",
                                size: "",
                                roles: vec![],
                                nodes: body.clone(),
                            };
                            text += &Self::lower(&nested)?.dump(&nested, true)?;
                            text += if matches!(h.nodes[k], Effect::While(..)) {
                                "endwhile\n"
                            } else {
                                "endloop\n"
                            };
                        }
                    }
                    Op::Read(prev, k, right) => {
                        if let Effect::If(l, _, r) = h.nodes[k] {
                            text += &format!("read m{prev} v{v} {}\n", if right { r } else { l })
                        }
                    }
                    _ => (),
                }
            }
            match block.term.as_ref().unwrap() {
                Term::Branch(cmp, l, r, a, b) => {
                    text += &format!("branch v{l} {cmp} v{r} {a} {b}\n")
                }
                Term::Jump(t, args) => text += &format!("jump {t} m{}\n", args[0]),
                Term::Return(args) => text += &format!("accept m{}\n", args[0]),
            }
        }
        Ok(text)
    }
}
