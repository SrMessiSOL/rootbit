//! Declarative account effects for handlers with a fixed set of accounts.
//! Each memory operand is checked against its declared payload before emission.
use super::*;
use crate::effects::{Contract, Effect, Handler};
mod flow;
use std::collections::HashSet;
const PTR: i16 = -528;
const RAW: i16 = -1040;
const SEEDS: i16 = -1552;
const TABLE: i16 = -1808;
const METAS: i16 = -2064;
const INFOS: i16 = -2960;
const OTHER: i16 = -3472;
const TOKEN22: &str = "06ddf6e1ee758fde18425dbce46ccddab61afc4d83b90d27febdf928d8a18bfc";
const ATA: &str = "8c97258f4e2489f1bb3d1029148e0d830b5a1399daff1084048e7bd8dbe9f859";
const SYSTEM_KEY: &str = "0000000000000000000000000000000000000000000000000000000000000000";
const TOKEN: &str = "06ddf6e1d765a193d9cbe146ceeb79ac1cb485ed5f5b37913a8cf5857eff00a9";
#[derive(Clone, Copy, PartialEq, Eq)]
struct Entry {
    ptr: i16,
    size: i16,
    write: bool,
    sign: bool,
    owned: bool,
    program: bool,
    spl: bool,
    modern: bool,
    ata: bool,
    system: bool,
    opaque: bool,
}
#[derive(Default, Clone, PartialEq, Eq)]
struct Scope {
    values: HashMap<String, i16>,
    accounts: HashMap<String, Entry>,
    size: i16,
    derived: bool,
    closed: bool,
    loop_depth: i16,
}
fn hex(s: &str) -> R<Vec<u8>> {
    if s.is_empty()
        || s.len() > 1024
        || !s.bytes().all(|v| v.is_ascii_hexdigit())
        || !s.len().is_multiple_of(2)
    {
        return Err("bad hex literal".into());
    }
    Ok(s.as_bytes()
        .chunks_exact(2)
        .map(|b| u8::from_str_radix(std::str::from_utf8(b).unwrap(), 16).unwrap())
        .collect())
}
fn num(s: &str) -> R<i16> {
    s.parse::<i16>()
        .ok()
        .filter(|v| (0..=4096).contains(v))
        .ok_or("expected 0..4096".into())
}
fn range(off: i16, len: i16, size: i16) -> R<()> {
    if len < 1 || off + len > size {
        Err("access outside declared payload".into())
    } else {
        Ok(())
    }
}
fn chunks(len: i16) -> impl Iterator<Item = (i16, i16)> {
    let mut at = 0;
    std::iter::from_fn(move || {
        if at >= len {
            return None;
        }
        let n = if len - at >= 8 { 8 } else { 1 };
        let start = at;
        at += n;
        Some((start, n))
    })
}
impl Code {
    fn immutable_extension(&mut self) {
        for (i, b) in [2, 7, 0, 0, 0].iter().enumerate() {
            self.check_byte(6, 88 + 165 + i as i16, *b)
        }
    }

    fn base(&mut self, r: u8, a: Entry) {
        self.emit(0x79, 0xa0 | r, a.ptr, 0)
    }
    fn copy_bytes(&mut self, d: (u8, i16), src: (u8, i16), len: i16) {
        for (i, n) in chunks(len) {
            self.emit(
                if n == 8 { 0x79 } else { 0x71 },
                2 | (src.0 << 4),
                src.1 + i,
                0,
            );
            self.emit(if n == 8 { 0x7b } else { 0x73 }, 0x20 | d.0, d.1 + i, 0)
        }
    }
    fn equal_bytes(&mut self, x: (u8, i16), y: (u8, i16), len: i16) {
        for (i, n) in chunks(len) {
            let op = if n == 8 { 0x79 } else { 0x71 };
            self.emit(op, 2 | (x.0 << 4), x.1 + i, 0);
            self.emit(op, 3 | (y.0 << 4), y.1 + i, 0);
            self.reject(0x5d, 0x32, 0)
        }
    }
    fn literal(&mut self, off: i16, bytes: &[u8]) {
        for (i, v) in bytes.iter().enumerate() {
            self.imm(2, (*v).into());
            self.emit(0x73, 0x2a, off + i as i16, 0)
        }
    }
}
impl Scope {
    fn entry(&self, n: &str) -> R<Entry> {
        self.accounts
            .get(n)
            .copied()
            .ok_or_else(|| format!("undeclared account {n}"))
    }
    fn header(&mut self, c: &mut Code, roles: &[&str], tag: &[u8]) -> R<()> {
        c.ptr(6, 1, 8);
        for (i, r) in roles.iter().enumerate() {
            let words = r.split(':').collect::<Vec<_>>();
            let [id, mode, ty] = words.as_slice() else {
                return Err("expected name:mode:type".into());
            };
            if !name(id)
                || self.accounts.contains_key(*id)
                || !matches!(*mode, "r" | "w" | "s" | "ws")
            {
                return Err("bad account declaration".into());
            }
            if let Some(other) = ty.strip_prefix('=') {
                let target = self.entry(other)?;
                if *mode != "r" || !target.program {
                    return Err("alias only allowed for pinned programs".into());
                }
                c.check_byte(6, 0, ((target.ptr - PTR) / 8) as u8);
                self.accounts.insert(id.to_string(), target);
                c.emit(7, 6, 0, 8);
                continue;
            }
            let mut a = Entry {
                ptr: PTR + 8 * i as i16,
                size: 0,
                write: mode.contains('w'),
                sign: mode.contains('s'),
                owned: false,
                program: false,
                spl: matches!(*ty, "@token" | "@token22"),
                modern: matches!(*ty, "@token22" | "token22" | "mint22" | "immutable22"),
                ata: *ty == "@ata",
                system: *ty == "@system",
                opaque: *ty == "key",
            };
            c.check_byte(6, 0, 255);
            c.save(a.ptr, 6);
            if a.write {
                c.check_byte(6, 2, 1)
            }
            if a.sign {
                c.check_byte(6, 1, 1)
            }
            if let Some(key) = ty.strip_prefix('@') {
                let bytes = hex(match key {
                    "token" => TOKEN,
                    "token22" => TOKEN22,
                    "ata" => ATA,
                    "system" => SYSTEM_KEY,
                    _ => key,
                })?;
                if bytes.len() != 32 || *mode != "r" {
                    return Err("program requires 32 byte key and read-only mode".into());
                }
                c.check_byte(6, 3, 1);
                c.literal(RAW, &bytes);
                c.equal_bytes((6, 8), (10, RAW), 32);
                a.program = true;
            } else {
                c.check_byte(6, 3, 0);
                a.size = match *ty {
                    "token" | "mint" | "token22" | "mint22" | "immutable22" => {
                        c.literal(RAW, &hex(if a.modern { TOKEN22 } else { TOKEN })?);
                        c.equal_bytes((6, 40), (10, RAW), 32);
                        match *ty {
                            "mint" | "mint22" => 82,
                            "immutable22" => 170,
                            _ => 165,
                        }
                    }
                    "wallet" => {
                        for k in [40, 48, 56, 64] {
                            c.check_word(6, k, 0)
                        }
                        0
                    }
                    "key" => 0,
                    _ => {
                        a.owned = true;
                        num(ty)?
                    }
                };
                if *ty != "key" {
                    c.check_word(6, 80, a.size.into())
                }
                if matches!(*ty, "mint" | "mint22") {
                    c.check_byte(6, 88 + 45, 1)
                }
                if *ty == "immutable22" {
                    c.immutable_extension()
                }
                if matches!(*ty, "token" | "token22" | "immutable22") {
                    c.check_byte(6, 88 + 108, 1)
                }
            }
            self.accounts.insert(id.to_string(), a);
            c.emit(0x79, 0x62, 80, 0);
            c.reject(0x25, 2, 10485760);
            c.emit(7, 2, 0, 7);
            c.emit(0x57, 2, 0, -8);
            c.emit(0x0f, 0x26, 0, 0);
            c.emit(7, 6, 0, 10336)
        }
        c.check_word(6, 0, self.size.into());
        c.ptr(8, 6, 8);
        c.ptr(7, 8, self.size);
        for (j, b) in tag.iter().enumerate() {
            c.check_byte(8, j as i16, *b)
        }
        for role in roles {
            let a = self.entry(role.split(':').next().unwrap())?;
            if a.owned {
                c.base(6, a);
                c.equal_bytes((6, 40), (7, 0), 32)
            }
        }
        Ok(())
    }
    fn pack(&self, c: &mut Code, at: i16, max: i16, parts: &[&str]) -> R<i16> {
        let mut used = 0;
        for part in parts {
            let dst = at + used;
            let v = part.split(':').collect::<Vec<_>>();
            let (reg, off, n) = match v.as_slice() {
                ["hex", s] => {
                    let b = hex(s)?;
                    range(used, b.len() as i16, max)?;
                    c.literal(dst, &b);
                    used += b.len() as i16;
                    continue;
                }
                ["value", id] => (10, *self.values.get(*id).ok_or("unknown scalar value")?, 8),
                ["pid"] => (7, 0, 32),
                ["pda"] if self.derived => (10, FOUND, 32),
                ["key", id] => {
                    c.base(6, self.entry(id)?);
                    (6, 8, 32)
                }
                ["arg", o, l] => {
                    let (o, l) = (num(o)?, num(l)?);
                    range(o, l, self.size)?;
                    (8, o, l)
                }
                ["data", id, o, l] => {
                    let a = self.entry(id)?;
                    let (o, l) = (num(o)?, num(l)?);
                    range(o, l, a.size)?;
                    c.base(6, a);
                    (6, 88 + o, l)
                }
                _ => return Err(format!("unsupported operand {part}")),
            };
            range(used, n, max)?;
            c.copy_bytes((10, dst), (reg, off), n);
            used += n;
        }
        Ok(used)
    }
    fn derive(&mut self, c: &mut Code, seeds: &[&str]) -> R<()> {
        if !(1..=15).contains(&seeds.len()) {
            return Err("expected 1..15 seeds".into());
        }
        for (j, seed) in seeds.iter().enumerate() {
            let off = SEEDS + 32 * j as i16;
            let d = TABLE + 16 * j as i16;
            let len = self.pack(c, off, 32, &[seed])?;
            c.address(d, 10, off);
            c.number(d + 8, len.into())
        }
        let n = seeds.len() as i16;
        c.ptr(1, 10, TABLE);
        c.imm(2, n.into());
        c.mov(3, 7);
        c.ptr(4, 10, FOUND);
        c.ptr(5, 10, BUMP);
        c.call_checked(0x48504a38);
        c.address(TABLE + 16 * n, 10, BUMP);
        c.number(TABLE + 16 * n + 8, 1);
        c.address(SIGN, 10, TABLE);
        c.number(SIGN + 8, i32::from(n) + 1);
        self.derived = true;
        Ok(())
    }
    fn invoke(&self, c: &mut Code, target: &str, metas: &str, bytes: i16) -> R<()> {
        self.invoke_inner(c, target, metas, bytes, false)
    }
    fn invoke_inner(
        &self,
        c: &mut Code,
        target: &str,
        metas: &str,
        bytes: i16,
        own_ata: bool,
    ) -> R<()> {
        let program = self.entry(target)?;
        if !program.program {
            return Err("callee must have a pinned program id".into());
        }
        let mut signed = false;
        let mut seen = HashSet::new();
        let items = metas.split(',').collect::<Vec<_>>();
        if items.len() > 16 {
            return Err("too many CPI metas".into());
        }
        for (i, m) in items.iter().enumerate() {
            let (id, access) = m.split_once(':').ok_or("missing CPI privileges")?;
            let a = self.entry(id)?;
            let payer_wallet =
                own_ata && program.ata && i == 2 && access == "r" && items[0] == format!("{id}:ws");
            if !(seen.insert(a.ptr) || payer_wallet)
                || (a.program && access != "r")
                || !matches!(access, "r" | "w" | "s" | "ws" | "p" | "wp")
            {
                return Err("invalid CPI meta".into());
            }
            let write = access.contains('w');
            let sign = access.contains('s');
            let pda = access.contains('p');
            if write && !a.write || sign && !a.sign || pda && !self.derived {
                return Err("undeclared CPI privilege".into());
            }
            c.base(6, a);
            if pda {
                signed = true;
                c.equal_bytes((6, 8), (10, FOUND), 32)
            }
            let m = METAS + i as i16 * 16;
            let info = INFOS + i as i16 * 56;
            c.address(m, 6, 8);
            c.number(m + 8, i32::from(write) + 256 * i32::from(sign || pda));
            for (d, o) in [(0, 8), (8, 72), (24, 88), (32, 40)] {
                c.address(info + d, 6, o)
            }
            c.emit(0x79, 0x62, 80, 0);
            c.save(info + 16, 2);
            c.number(info + 40, -1);
            c.emit(0x61, 0x62, 1, 0);
            c.emit(0x57, 2, 0, 0xffffff);
            c.save(info + 48, 2)
        }
        let n = items.len() as i32;
        c.base(6, program);
        c.address(IX, 6, 8);
        c.address(IX + 8, 10, METAS);
        c.number(IX + 16, n);
        c.address(IX + 24, 10, RAW);
        c.number(IX + 32, bytes.into());
        c.ptr(1, 10, IX);
        c.ptr(2, 10, INFOS);
        c.imm(3, n);
        c.ptr(4, 10, SIGN);
        c.imm(5, i32::from(signed));
        c.call_checked(0xa22b9c85);
        for item in items {
            let a = self.entry(item.split_once(':').unwrap().0)?;
            if a.size > 0 {
                c.base(6, a);
                c.check_word(6, 80, a.size.into());
                if a.owned {
                    c.equal_bytes((6, 40), (7, 0), 32)
                } else {
                    c.literal(RAW, &hex(if a.modern { TOKEN22 } else { TOKEN })?);
                    c.equal_bytes((6, 40), (10, RAW), 32)
                }
            }
        }
        Ok(())
    }
}

impl Scope {
    fn emit_region(&self, c: &mut Code, body: &[Effect]) -> R<()> {
        let mut inner = self.clone();
        inner.loop_depth += 1;
        let handler = Handler {
            tag: "",
            size: "",
            roles: vec![],
            nodes: body.to_vec(),
        };
        flow::Graph::lower(&handler)?.emit(&handler, inner, c)?;
        Ok(())
    }
    fn action(&mut self, c: &mut Code, op: &Effect) -> R<()> {
        if self.closed {
            return Err("close or resize must be terminal".into());
        }
        if self.loop_depth > 0
            && matches!(
                op,
                Effect::Create(..)
                    | Effect::Close(..)
                    | Effect::Resize(..)
                    | Effect::Ata(..)
                    | Effect::Derive(..)
            )
        {
            return Err("loop body must preserve layouts and signer bindings".into());
        }
        match op {
            Effect::If(..) | Effect::Else | Effect::End => {
                return Err("unlowered control flow".into());
            }
            Effect::Derive(parts) => self.derive(c, parts)?,
            Effect::Assert(left, cmp, right) => {
                let n = self.pack(c, RAW, 512, &[left])?;
                if self.pack(c, OTHER, 512, &[right])? != n {
                    return Err("size mismatch".into());
                }
                match *cmp {
                    "==" => c.equal_bytes((10, RAW), (10, OTHER), n),
                    ">=" if n == 8 => {
                        c.emit(0x79, 0xa2, RAW, 0);
                        c.emit(0x79, 0xa3, OTHER, 0);
                        c.reject(0xad, 0x32, 0)
                    }
                    _ => return Err("unsupported predicate".into()),
                }
            }
            Effect::Let(id, parts) => {
                if self.values.len() >= 16 || self.values.contains_key(*id) {
                    return Err("duplicate scalar or too many bindings".into());
                }
                let mut names = Names::default();
                let mut refs = vec![];
                let mut tokens = vec![];
                for part in parts {
                    if part.contains(':') {
                        let key = format!("operand{}", refs.len());
                        names.input.insert(key.clone(), refs.len());
                        refs.push(*part);
                        tokens.push(key);
                    } else {
                        if part.bytes().any(|b| b.is_ascii_alphabetic() || b == b'_') {
                            return Err("expected decimal or packed operand".into());
                        }
                        tokens.push(part.to_string());
                    }
                }
                let expr = tokens.join(" ");
                let mut parser = Parser::new(&names, &expr)?;
                let e = parser.expr(1)?;
                parser.end()?;
                let mut ir = Ir {
                    blocks: vec![Block::default()],
                    current: 0,
                    ops: vec![],
                    state: vec![],
                };
                let root = ir.lower(&e)?;
                // 16 live bindings below OTHER, followed by 62 transient SSA words.
                if ir.ops.len() > 62 - self.loop_depth as usize {
                    return Err("scalar expression exceeds stack budget".into());
                }
                let at = |i: usize| OTHER - 136 - 8 * i as i16;
                for (i, op) in ir.ops.iter().enumerate() {
                    match op {
                        Op::Input(j) => {
                            if self.pack(c, at(i), 8, &[refs[*j]])? != 8 {
                                return Err("expected u64 operand".into());
                            }
                        }
                        Op::Literal(v) => c.literal(at(i), &v.to_le_bytes()),
                        Op::Binary(op, x, y) => {
                            c.emit(0x79, 0xa2, at(*x), 0);
                            c.emit(0x79, 0xa3, at(*y), 0);
                            c.binary(op);
                            c.save(at(i), 2)
                        }
                        _ => return Err("unsupported scalar op".into()),
                    }
                }
                let dst = OTHER - 8 * (1 + self.values.len() as i16);
                c.copy_bytes((10, dst), (10, at(root)), 8);
                self.values.insert(id.to_string(), dst);
            }
            Effect::Store(id, off, parts) => {
                let a = self.entry(id)?;
                let offset = num(off)?;
                if !a.owned || !a.write {
                    return Err("store requires writable program account".into());
                }
                let n = self.pack(c, RAW, 512, parts)?;
                range(offset, n, a.size)?;
                c.base(6, a);
                c.copy_bytes((6, 88 + offset), (10, RAW), n)
            }
            Effect::Create(sys, payer, id, size) => {
                let a = self.entry(id)?;
                let p = self.entry(payer)?;
                let n = num(size)?;
                if !a.sign
                    || !p.sign
                    || !a.write
                    || !p.write
                    || a.size != 0
                    || a.owned
                    || n == 0
                    || id == payer
                {
                    return Err("invalid create privileges".into());
                }
                c.base(6, self.entry(sys)?);
                for j in [8, 16, 24, 32] {
                    c.check_word(6, j, 0)
                }
                c.base(6, a);
                c.check_word(6, 80, 0);
                c.check_word(6, 72, 0);
                c.rent(n);
                c.number(RAW, 0);
                c.save(RAW + 4, 4);
                c.number(RAW + 12, n.into());
                c.copy_bytes((10, RAW + 20), (7, 0), 32);
                self.invoke(c, sys, &format!("{payer}:ws,{id}:ws"), 52)?;
                c.base(6, a);
                c.check_word(6, 80, n.into());
                c.equal_bytes((6, 40), (7, 0), 32);
                self.accounts.insert(
                    id.to_string(),
                    Entry {
                        owned: true,
                        size: n,
                        ..a
                    },
                );
            }
            Effect::TokenSend(program, metas, amount, decimals, quote) => {
                let target = self.entry(program)?;
                let mut modes = metas
                    .split(',')
                    .map(|m| m.split_once(':').map(|(_, mode)| mode));
                if !target.spl
                    || (quote.is_some() && !target.modern)
                    || !["w", "r", "w"]
                        .into_iter()
                        .all(|m| modes.next() == Some(Some(m)))
                    || !match modes.next().flatten() {
                        Some("s" | "p") => true,
                        Some("r") => modes.any(|m| matches!(m, Some("s" | "p"))),
                        _ => false,
                    }
                {
                    return Err("invalid token_send program or permissions".into());
                }
                let mut n = self.pack(
                    c,
                    RAW,
                    2,
                    &[if quote.is_some() {
                        "hex:1a01"
                    } else {
                        "hex:0c"
                    }],
                )?;
                for (part, width) in [(Some(*amount), 8), (Some(*decimals), 1), (*quote, 8)] {
                    if let Some(value) = part {
                        if self.pack(c, RAW + n, width, &[value])? != width {
                            return Err("invalid token_send field width".into());
                        }
                        n += width;
                    }
                }
                self.invoke(c, program, metas, n)?
            }
            Effect::Transfer(program, from, mint, to, auth, amount) => {
                let (_, mode) = auth
                    .split_once(':')
                    .ok_or("expected authority:s or authority:p")?;
                if !matches!(mode, "s" | "p") || !self.entry(program)?.spl {
                    return Err("expected SPL program and authority".into());
                }
                for (id, size) in [(from, 165), (mint, 82), (to, 165)] {
                    let a = self.entry(id)?;
                    if (a.size != size && !(size == 165 && a.size == 170))
                        || a.owned
                        || a.modern != self.entry(program)?.modern
                    {
                        return Err("incorrect SPL account type".into());
                    }
                }
                let n = self.pack(
                    c,
                    RAW,
                    512,
                    &["hex:0c", amount, &format!("data:{mint}:44:1")],
                )?;
                if n != 10 {
                    return Err("expected u64 transfer amount".into());
                }
                // Keep expected balances outside CPI metadata and payload scratch.
                c.emit(0x79, 0xa3, RAW + 1, 0);
                for (id, off, subtract) in [(from, OTHER, true), (to, OTHER + 8, false)] {
                    c.base(6, self.entry(id)?);
                    c.emit(0x79, 0x62, 88 + 64, 0);
                    if subtract {
                        c.reject(0xad, 0x32, 0);
                        c.emit(0x1f, 0x32, 0, 0)
                    } else {
                        c.emit(0x0f, 0x32, 0, 0);
                        c.reject(0xad, 0x32, 0)
                    }
                    c.save(off, 2);
                }
                self.invoke(c, program, &format!("{from}:w,{mint}:r,{to}:w,{auth}"), n)?;
                for (id, off) in [(from, OTHER), (to, OTHER + 8)] {
                    c.base(6, self.entry(id)?);
                    c.equal_bytes((6, 88 + 64), (10, off), 8);
                    c.base(9, self.entry(mint)?);
                    c.equal_bytes((6, 88), (9, 8), 32)
                }
            }
            Effect::Owner(program, token, auth, new_owner) => {
                let (_, mode) = auth
                    .split_once(':')
                    .ok_or("expected authority:s or authority:p")?;
                let a = self.entry(token)?;
                if !matches!(mode, "s" | "p")
                    || !self.entry(program)?.spl
                    || a.modern != self.entry(program)?.modern
                    || a.size != 165
                    || a.owned
                {
                    return Err("expected SPL token account and authority".into());
                }
                let n = self.pack(c, RAW, 512, &["hex:060201", new_owner])?;
                if n != 35 {
                    return Err("expected pubkey".into());
                }
                c.copy_bytes((10, OTHER), (10, RAW + 3), 32);
                self.invoke(c, program, &format!("{token}:w,{auth}"), n)?;
                c.base(6, a);
                c.equal_bytes((6, 88 + 32), (10, OTHER), 32)
            }
            Effect::Ata(ata, spl, sys, payer, dest, wallet, mint) => {
                let t = self.entry(spl)?;
                let a = self.entry(dest)?;
                let m = self.entry(mint)?;
                if !self.entry(ata)?.ata
                    || !self.entry(sys)?.system
                    || !t.spl
                    || !a.opaque
                    || !a.write
                    || m.owned
                    || m.size != 82
                    || m.modern != t.modern
                {
                    return Err(
                        "expected ATA and token program, system, writable key and matching mint"
                            .into(),
                    );
                }
                // The ATA program enforces the canonical wallet/program/mint address.
                c.imm(2, 1);
                c.emit(0x73, 0x2a, RAW, 0);
                self.invoke_inner(
                    c,
                    ata,
                    &format!("{payer}:ws,{dest}:w,{wallet}:r,{mint}:r,{sys}:r,{spl}:r"),
                    1,
                    payer == wallet,
                )?;
                c.base(6, a);
                let size = if t.modern { 170 } else { 165 };
                c.check_word(6, 80, size.into());
                if t.modern {
                    c.immutable_extension()
                }
                for (id, off) in [(spl, 40), (wallet, 88 + 32), (mint, 88)] {
                    c.base(9, self.entry(id)?);
                    c.equal_bytes((6, off), (9, 8), 32)
                }
                c.check_byte(6, 88 + 108, 1);
                self.accounts.insert(
                    dest.to_string(),
                    Entry {
                        size,
                        modern: t.modern,
                        opaque: false,
                        ..a
                    },
                );
            }
            Effect::While(left, cmp, right, limit, body) => {
                let cap = num(limit)?;
                if cap == 0 || self.loop_depth >= 8 {
                    return Err("invalid while bound".into());
                }
                let slot = -4096 + 8 * self.loop_depth;
                c.imm(2, cap.into());
                c.emit(0x7b, 0x2a, slot, 0);
                let head = c.words.len();
                if self.pack(c, RAW, 8, &[left])? != 8 || self.pack(c, OTHER, 8, &[right])? != 8 {
                    return Err("while operands must be u64".into());
                }
                c.emit(0x79, 0xa2, RAW, 0);
                c.emit(0x79, 0xa3, OTHER, 0);
                let exit = c.words.len();
                c.emit(inverse(cmp), 0x32, 0, 0);
                // Evaluate the condition before rejecting an exhausted budget.
                c.emit(0x79, 0xa2, slot, 0);
                c.reject(0x15, 2, 0);
                c.emit(0x07, 2, 0, -1);
                c.emit(0x7b, 0x2a, slot, 0);
                self.emit_region(c, body)?;
                let span =
                    i16::try_from(c.words.len() + 1 - head).map_err(|_| "while branch range")?;
                c.emit(5, 0, -span, 0);
                let skip =
                    i16::try_from(c.words.len() - exit - 1).map_err(|_| "while exit range")?;
                c.words[exit][2..4].copy_from_slice(&skip.to_le_bytes());
            }
            Effect::Loop(count, limit, body) => {
                let cap = num(limit)?;
                if cap == 0 || self.loop_depth >= 8 || self.pack(c, OTHER, 8, &[count])? != 8 {
                    return Err("expected u64 loop count and positive limit".into());
                }
                // Keep the counter below transient arithmetic and outside CPI scratch.
                let slot = -4096 + 8 * self.loop_depth;
                c.emit(0x79, 0xa2, OTHER, 0);
                c.reject(0x25, 2, cap.into());
                c.emit(0x7b, 0x2a, slot, 0);
                let skip = c.words.len();
                c.emit(0x15, 2, 0, 0);
                let head = c.words.len();
                self.emit_region(c, body)?;
                c.emit(0x79, 0xa2, slot, 0);
                c.emit(0x07, 2, 0, -1);
                c.emit(0x7b, 0x2a, slot, 0);
                let span =
                    i16::try_from(c.words.len() + 1 - head).map_err(|_| "loop branch range")?;
                c.emit(0x55, 2, -span, 0);
                c.words[skip][2..4].copy_from_slice(&span.to_le_bytes());
            }
            Effect::InvokeLoop(count, limit, target, metas, parts) => {
                let cap = num(limit)?;
                if cap == 0 || self.pack(c, OTHER, 8, &[count])? != 8 {
                    return Err("expected u64 count and positive limit".into());
                }
                // OTHER is scratch outside the payload, CPI descriptors and live bindings.
                c.emit(0x79, 0xa2, OTHER, 0);
                c.reject(0x25, 2, cap.into());
                let skip = c.words.len();
                c.emit(0x15, 2, 0, 0);
                let head = c.words.len();
                let n = self.pack(c, RAW, 512, parts)?;
                self.invoke(c, target, metas, n)?;
                c.emit(0x79, 0xa2, OTHER, 0);
                c.emit(0x07, 2, 0, -1);
                c.emit(0x7b, 0x2a, OTHER, 0);
                let span =
                    i16::try_from(c.words.len() + 1 - head).map_err(|_| "loop branch range")?;
                c.emit(0x55, 2, -span, 0);
                c.words[skip][2..4].copy_from_slice(&span.to_le_bytes());
            }
            Effect::Resize(id, size, limit) => {
                let a = self.entry(id)?;
                let cap = num(limit)?;
                if !a.owned || !a.write || self.pack(c, OTHER, 8, &[size])? != 8 {
                    return Err("resize requires writable owned account and u64 length".into());
                }
                c.base(6, a);
                c.check_word(6, 80, a.size.into());
                c.equal_bytes((6, 40), (7, 0), 32);
                c.emit(0x79, 0xa2, OTHER, 0);
                c.reject(0x25, 2, cap.into());
                // Zero the newly exposed suffix, then commit the serialized length.
                c.emit(0xb7, 3, 0, a.size.into());
                c.emit(0xb7, 4, 0, 0);
                c.emit(0x3d, 0x23, 5, 0);
                c.emit(0xbf, 0x65, 0, 0);
                c.emit(0x0f, 0x35, 0, 0);
                c.emit(0x73, 0x45, 88, 0);
                c.emit(0x07, 3, 0, 1);
                c.emit(0xad, 0x23, -5, 0);
                c.emit(0x7b, 0x26, 80, 0);
                self.closed = true;
            }
            Effect::Invoke(target, metas, parts) => {
                let n = self.pack(c, RAW, 512, parts)?;
                self.invoke(c, target, metas, n)?
            }
            Effect::Close(id, to) => {
                let a = self.entry(id)?;
                let dst = self.entry(to)?;
                if !a.write || !a.owned || !dst.write || a.ptr == dst.ptr {
                    return Err("invalid close".into());
                }
                c.base(6, a);
                c.base(9, dst);
                c.emit(0x79, 0x62, 72, 0);
                c.emit(0x79, 0x93, 72, 0);
                c.emit(0x0f, 0x32, 0, 0);
                c.reject(0xad, 0x32, 0);
                c.emit(0x7b, 0x29, 72, 0);
                c.imm(2, 0);
                for off in [40, 48, 56, 64, 72, 80] {
                    c.emit(0x7b, 0x26, off, 0)
                }
                self.closed = true;
            }
        }
        Ok(())
    }
}
pub(crate) fn compile(ir: &Contract) -> R<Vec<u8>> {
    let mut c = Code::default();
    let mut tags: Vec<Vec<u8>> = vec![];
    // Locate the instruction once, before dispatching by tag. Duplicate records use 8 bytes.
    c.emit(0x79, 0x12, 0, 0);
    c.reject(0x25, 2, 16);
    c.ptr(9, 1, 8);
    for i in 0..16 {
        let end = c.words.len();
        c.emit(0xb5, 2, 0, i);
        c.emit(0x71, 0x93, 0, 0);
        let dup = c.words.len();
        c.emit(0x55, 3, 0, 255);
        c.emit(0x79, 0x93, 80, 0);
        c.reject(0x25, 3, 10485760);
        c.emit(7, 3, 0, 7);
        c.emit(0x57, 3, 0, -8);
        c.emit(0x0f, 0x39, 0, 0);
        c.emit(7, 9, 0, 10328);
        c.patch_here(dup);
        c.emit(7, 9, 0, 8);
        c.patch_here(end);
    }

    for handler in &ir.0 {
        let roles = &handler.roles;
        let size = handler.size;
        let tag = handler.tag;
        if !(1..=16).contains(&roles.len()) {
            return Err("entry requires 1..16 accounts".into());
        }
        let tag = hex(tag)?;
        if tag.len() > 32
            || tags
                .iter()
                .any(|k| k.starts_with(&tag) || tag.starts_with(k))
        {
            return Err("overlapping or long tag".into());
        }
        tags.push(tag.clone());
        let mut scope = Scope {
            size: num(size)?,
            ..Scope::default()
        };
        if tag.len() > scope.size as usize {
            return Err("tag exceeds input".into());
        }
        c.emit(0x79, 0x12, 0, 0);
        let mut skips = vec![c.words.len()];
        c.emit(0x55, 2, 0, roles.len() as i32);
        c.emit(0x79, 0x92, 0, 0);
        skips.push(c.words.len());
        c.emit(0x55, 2, 0, scope.size.into());
        for (j, &byte) in tag.iter().enumerate() {
            c.emit(0x71, 0x92, 8 + j as i16, 0);
            skips.push(c.words.len());
            c.emit(0x55, 2, 0, byte.into())
        }

        scope.header(&mut c, roles, &tag)?;
        flow::Graph::lower(handler)?.emit(handler, scope, &mut c)?;
        c.imm(0, 0);
        c.emit(0x95, 0, 0, 0);
        if c.words.len() > 31990 {
            return Err("contract exceeds instruction cap".into());
        }
        for skip in skips {
            c.patch_here(skip)
        }
    }
    if tags.is_empty() {
        return Err("no entries".into());
    }
    c.imm(0, 1);
    c.emit(0x95, 0, 0, 0);
    c.finish()
}

pub(crate) fn dump(ir: &Contract) -> R<String> {
    let blocks =
        ir.0.iter()
            .any(|h| h.nodes.iter().any(|n| matches!(n, Effect::If(..))));
    let regions = ir.0.iter().any(|h| {
        h.nodes
            .iter()
            .any(|n| matches!(n, Effect::Loop(..) | Effect::While(..)))
    });
    let mut text = String::from(if regions {
        "effects-v3\n"
    } else if blocks {
        "effects-v2\n"
    } else {
        "effects-v1\n"
    });
    for h in &ir.0 {
        text += &format!("entry {} {} {}\n", h.tag, h.size, h.roles.join(" "));
        text += &flow::Graph::lower(h)?.dump(h, blocks || regions)?
    }
    Ok(text)
}
