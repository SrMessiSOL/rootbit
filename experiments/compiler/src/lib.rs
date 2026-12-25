pub mod frontend;
mod effects;
use std::collections::HashMap;
mod extended;
mod sbpf;
mod types;
type R<T> = Result<T, String>;
#[derive(Clone, Debug)]
enum E {
    Num(u64),
    Index(Box<E>, Vec<E>),
    Input(usize),
    Field(usize, bool),
    Bin(String, Box<E>, Box<E>),
}
type Pred = (E, String, E);
enum St {
    Bind(E),
    Leave(usize),
    Set(usize, E, u64),
    Check(Pred),
    If(Pred, Vec<St>, Vec<St>),
    Loop(Pred, u64, Vec<St>),
}
struct Init {
    tag: Vec<u8>,
    seed: Vec<u8>,
}
struct Region {
    start: usize,
    base: i16,
    len: i16,
    signer: bool,
}
pub struct Program {
    anchor_errors: bool,
    trailing: bool,
    regions: Vec<Region>,
    init: Option<Init>,
    inputs: Layout,
    fields: Layout,
    body: Vec<St>,
    post: Vec<Pred>,
}
#[derive(Default)]
struct Names {
    types: types::Types,
    views: HashMap<String, E>,
    reserved: std::collections::HashSet<String>,
    account: Layout,
    writable: HashMap<String, usize>,
    locals: HashMap<String, usize>,
    input: HashMap<String, usize>,
    field: HashMap<String, usize>,
}
fn name(s: &str) -> bool {
    !s.is_empty()
        && !s.as_bytes()[0].is_ascii_digit()
        && s.bytes().all(|x| x.is_ascii_alphanumeric() || x == b'_')
}
#[derive(Clone, Copy, Debug)]
enum Width {
    U8,
    U16,
    U32,
    U64,
}
impl Width {
    fn bytes(self) -> i16 {
        match self {
            Self::U8 => 1,
            Self::U16 => 2,
            Self::U32 => 4,
            Self::U64 => 8,
        }
    }
    fn max(self) -> u64 {
        u64::MAX >> (64 - 8 * self.bytes())
    }
}
struct Slot {
    name: String,
    offset: i16,
    width: Width,
}
#[derive(Default)]
struct Layout {
    prefix: Vec<u8>,
    slots: Vec<Slot>,
    size: i16,
}
impl Layout {
    fn add_prefix(&mut self, hex: &str) -> R<()> {
        if hex.is_empty() || hex.len() > 64 || !hex.len().is_multiple_of(2) {
            return Err("prefix requires 1..32 hex bytes".into());
        }
        for i in (0..hex.len()).step_by(2) {
            let pair = &hex[i..i + 2];
            if !pair.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err("invalid prefix".into());
            }
            self.prefix
                .push(u8::from_str_radix(pair, 16).map_err(|_| "invalid prefix")?);
        }
        let size = self.prefix.len() as i16;
        for slot in &mut self.slots {
            slot.offset += size
        }
        self.size += size;
        Ok(())
    }
    fn fits(&self, values: &[u64]) -> bool {
        self.slots.len() == values.len()
            && self
                .slots
                .iter()
                .zip(values)
                .all(|(slot, v)| *v <= slot.width.max())
    }
}
impl Program {
    pub fn layout(&self) -> String {
        let mut text = String::new();
        if self.regions.len() > 1 {
            for (i, r) in self.regions.iter().enumerate() {
                text += &format!(
                    "account[{i}] {} bytes signer={} first_slot={}\n",
                    r.len, r.signer, r.start
                )
            }
        }
        for (label, layout) in [("input", &self.inputs), ("account", &self.fields)] {
            text += &format!("{label} {} bytes\n", layout.size);
            if !layout.prefix.is_empty() {
                text += &format!("prefix {:02x?} @0\n", layout.prefix)
            }
            for field in &layout.slots {
                text += &format!(
                    "{} u{} @{}\n",
                    field.name,
                    field.width.bytes() * 8,
                    field.offset
                )
            }
        }
        text
    }
}
fn fields(words: &[&str], prefix: &str) -> R<(HashMap<String, usize>, Layout)> {
    if !(1..=64).contains(&words.len()) {
        return Err("expected 1..64 fields".into());
    }
    let mut names = HashMap::new();
    let mut layout = Layout::default();
    for (i, w) in words.iter().enumerate() {
        let (k, ty) = w.split_once(':').ok_or("missing field type")?;
        let width = match ty {
            "u8" => Width::U8,
            "u16" => Width::U16,
            "u32" => Width::U32,
            "u64" => Width::U64,
            _ => return Err(format!("unsupported type {ty}")),
        };
        let path = format!("{prefix}{k}");
        if names.insert(path.clone(), i).is_some() {
            return Err(format!("invalid or repeated {k}"));
        }
        layout.slots.push(Slot {
            name: path,
            offset: layout.size,
            width,
        });
        layout.size += width.bytes()
    }
    Ok((names, layout))
}
struct Parser<'a> {
    n: &'a Names,
    t: Vec<&'a str>,
    pos: usize,
}
impl<'a> Parser<'a> {
    fn new(n: &'a Names, mut s: &'a str) -> R<Self> {
        let mut t = vec![];
        while !s.trim_start().is_empty() {
            s = s.trim_start();
            let size = if ["==", "!=", "<=", ">=", "<<", ">>"]
                .iter()
                .any(|w| s.starts_with(w))
            {
                2
            } else {
                s.bytes()
                    .take_while(|c| {
                        c.is_ascii_alphanumeric() || matches!(c, b'_' | b'.' | b'[' | b']')
                    })
                    .count()
                    .max(1)
            };
            t.push(&s[..size]);
            s = &s[size..];
            if t.len() > 128 {
                return Err("too many tokens".into());
            }
        }
        Ok(Self { n, t, pos: 0 })
    }
    fn peek(&self) -> &'a str {
        self.t.get(self.pos).copied().unwrap_or("")
    }
    fn take(&mut self) -> &'a str {
        let x = self.peek();
        self.pos += 1;
        x
    }
    fn end(&self) -> R<()> {
        if self.pos == self.t.len() {
            Ok(())
        } else {
            Err("trailing tokens".into())
        }
    }
    fn expr(&mut self, min: usize) -> R<E> {
        let a = self.take();
        let mut l = match a {
            "(" => {
                let x = self.expr(1)?;
                if self.take() != ")" {
                    return Err("expected )".into());
                }
                x
            }
            "old" if self.peek() == "(" => {
                self.take();
                let i = *self
                    .n
                    .field
                    .get(self.take())
                    .ok_or("expected account field")?;
                if self.take() != ")" {
                    return Err("expected )".into());
                }
                E::Field(i, true)
            }
            _ if self.peek() == "(" => self.call(a)?,
            _ if a.ends_with(']')
                && !self.n.views.contains_key(a)
                && !self.n.field.contains_key(a)
                && !self.n.input.contains_key(a) =>
            {
                self.n.index(a)?
            }
            _ if self.n.views.contains_key(a) => self.n.views[a].clone(),
            _ if self.n.locals.contains_key(a) => E::Field(self.n.locals[a], false),
            _ if self.n.input.contains_key(a) => E::Input(self.n.input[a]),
            _ if self.n.field.contains_key(a) => E::Field(self.n.field[a], false),
            _ => E::Num(
                a.parse()
                    .map_err(|_| format!("expected u64 or declared name, got {a}"))?,
            ),
        };
        loop {
            let op = self.peek();
            let p = match op {
                "|" => 1,
                "^" => 2,
                "&" => 3,
                "<<" | ">>" => 4,
                "+" | "-" => 5,
                "*" | "/" | "%" => 6,
                _ => break,
            };
            if p < min {
                break;
            }
            self.take();
            l = E::Bin(op.into(), Box::new(l), Box::new(self.expr(p + 1)?))
        }
        Ok(l)
    }
    fn pred(&mut self) -> R<Pred> {
        if let [x, op, y] = self.t.as_slice()
            && let Some(t) = self.n.types.extra.get(*x)
            && let Some(count) = extended::wide(t)
        {
            return extended::compare(self.n, x, op, y, t, count);
        }
        let a = self.expr(1)?;
        let op = self.take();
        if !matches!(op, "==" | "!=" | "<" | ">" | "<=" | ">=") {
            return Err("expected comparison".into());
        }
        let b = self.expr(1)?;
        self.end()?;
        Ok((a, op.into(), b))
    }
}
pub fn parse(src: &str) -> R<Program> {
    if !src.is_ascii() {
        return Err("expected ASCII".into());
    }
    if src.contains('$') {
        return Err("reserved layout marker".into());
    }
    let lines = src.lines().map(str::trim).filter(|x| !x.is_empty());
    let mut lines = lines.peekable();
    if !matches!(lines.next().unwrap_or("").split_whitespace().collect::<Vec<_>>().as_slice(),["program",id] if name(id))
    {
        return Err("expected program name".into());
    }
    let mut types = types::Types::default();
    while let Some(line) = lines
        .next_if(|l| l.starts_with("enum ") || l.starts_with("struct ") || l.starts_with("fn "))
    {
        if line.starts_with("enum ") {
            types.enumeration(line)?
        } else if line.starts_with("fn ") {
            types.function(line)?
        } else {
            types.structure(line)?
        }
    }
    let mut reserved = std::collections::HashSet::new();
    let (input, mut inputs) = match lines
        .next()
        .unwrap_or("")
        .split_whitespace()
        .collect::<Vec<_>>()
        .as_slice()
    {
        ["input", rest @ ..] => {
            for w in rest {
                reserved.insert(w.split(':').next().unwrap().to_owned());
            }
            types.layout(rest, "")?
        }
        _ => return Err("expected input".into()),
    };
    let (mut field, mut account) = match lines
        .next()
        .unwrap_or("")
        .split_whitespace()
        .collect::<Vec<_>>()
        .as_slice()
    {
        ["account", a, "mut", "owned", rest @ ..] if name(a) && reserved.insert(a.to_string()) => {
            types.layout(rest, &format!("{a}."))?
        }
        _ => return Err("expected distinct mut owned account".into()),
    };
    let mut regions = vec![Region {
        start: 0,
        base: 8,
        len: account.size,
        signer: false,
    }];
    while let Some(line) = lines.next_if(|l| l.starts_with("account ")) {
        if regions.len() >= 3 {
            return Err("at most three fixed accounts".into());
        }
        let words = line.split_whitespace().collect::<Vec<_>>();
        let (id, extra, signer) = match words.as_slice() {
            ["account", id, "signer"] => (*id, Layout::default(), true),
            ["account", id, "mut", "owned", rest @ ..] => {
                let (ids, layout) = types.layout(rest, &format!("{id}."))?;
                let start = account.slots.len();
                for (k, i) in ids {
                    field.insert(k, i + start);
                }
                (*id, layout, false)
            }
            _ => return Err("expected signer or mut owned account".into()),
        };
        if !name(id) || !reserved.insert(id.to_string()) {
            return Err("invalid account name".into());
        }
        let prev = regions.last().unwrap();
        regions.push(Region {
            base: prev.base + 10336 + ((prev.len + 7) & !7),
            start: account.slots.len(),
            len: extra.size,
            signer,
        });
        account.size += extra.size;
        account.slots.extend(extra.slots);
    }
    let last = regions.last().unwrap();
    if i32::from(last.base)
        + 10336
        + i32::from((last.len + 7) & !7)
        + 8
        + i32::from(inputs.size)
        + 32
        > 32767
    {
        return Err("loader offsets exceed sBPF displacement".into());
    }
    if let Some(line) = lines.next_if(|l| l.starts_with("prefix ")) {
        if regions.len() != 1 {
            return Err("prefix requires one state account".into());
        }
        let parts = line.split_whitespace().collect::<Vec<_>>();
        let ["prefix", ix, data] = parts.as_slice() else {
            return Err("expected prefix INPUT_HEX ACCOUNT_HEX".into());
        };
        inputs.add_prefix(ix)?;
        account.add_prefix(data)?;
        regions[0].len = account.size;
    }
    let anchor_errors = lines.next_if_eq(&"abi anchor8").is_some();
    let trailing = anchor_errors || lines.next_if_eq(&"abi trailing").is_some();
    if trailing && inputs.prefix.is_empty() {
        return Err("abi trailing requires prefixes".into());
    }
    let init = if let Some(line) = lines.next_if(|l| l.starts_with("init ")) {
        let parts = line.split_whitespace().collect::<Vec<_>>();
        let (hex, seed) = match parts.as_slice() {
            ["init", hex, "signer"] => (*hex, vec![]),
            ["init", hex, "pda", seed] if name(seed) && seed.len() <= 32 => {
                (*hex, seed.as_bytes().to_vec())
            }
            _ => return Err("expected init HEX signer or init HEX pda SEED".into()),
        };
        let mut tag = Layout::default();
        tag.add_prefix(hex)?;
        if inputs.prefix.is_empty() || account.prefix.is_empty() || tag.prefix == inputs.prefix {
            return Err("init requires distinct instruction tags and account prefix".into());
        }
        Some(Init {
            tag: tag.prefix,
            seed,
        })
    } else {
        None
    };
    if anchor_errors && (init.is_some() || inputs.prefix.len() != 8 || account.prefix.len() != 8) {
        return Err("abi anchor8 requires two eight-byte prefixes and no init".into());
    }
    let mut n = Names {
        reserved,
        account,
        input,
        field,
        ..Names::default()
    };
    while let Some(line) = lines.next_if(|l| l.starts_with("slice ")) {
        types.slice(line, &mut n)?;
    }
    while let Some(line) = lines.next_if(|l| l.starts_with("ref ")) {
        let parts = line.split_whitespace().collect::<Vec<_>>();
        let ["ref", "mut", alias, "=", path] = parts.as_slice() else {
            return Err("expected ref mut NAME = ACCOUNT.FIELD".into());
        };
        if !name(alias)
            || !n.reserved.insert(alias.to_string())
            || !path.contains('.')
            || path.contains('[')
        {
            return Err("expected distinct alias and scalar field".into());
        }
        let idx = n
            .field
            .remove(*path)
            .ok_or("unknown or already borrowed field")?;
        n.field.insert(alias.to_string(), idx);
    }
    n.types = types;
    let mut post = vec![];
    let mut body: Vec<_> = lines.collect();
    if body.pop() != Some("accept") {
        return Err("expected final accept".into());
    }
    let mut it = body.into_iter().peekable();
    let mut body = extended::validate(&mut n)?;
    body.extend(block(&mut it, &mut n, &mut post, 0)?);
    if it.next().is_some() {
        return Err("unexpected block terminator".into());
    }
    if cost(&body) > 1_000_000 {
        return Err("structural execution bound exceeded".into());
    }
    Ok(Program {
        anchor_errors,
        trailing,
        regions,
        init,
        inputs,
        fields: n.account,
        body,
        post,
    })
}
fn cost(stmts: &[St]) -> u64 {
    stmts.iter().fold(0u64, |total, st| {
        total.saturating_add(1).saturating_add(match st {
            St::If(_, a, b) => cost(a).max(cost(b)),
            St::Loop(_, limit, b) => limit.saturating_mul(cost(b).saturating_add(1)),
            _ => 0,
        })
    })
}
fn block<'a>(
    it: &mut std::iter::Peekable<impl Iterator<Item = &'a str>>,
    n: &mut Names,
    post: &mut Vec<Pred>,
    depth: usize,
) -> R<Vec<St>> {
    if depth > 32 {
        return Err("nesting limit".into());
    }
    let mut out = vec![];
    let base = n.field.len() + n.locals.len();
    while let Some(&line) = it.peek() {
        if matches!(line, "end" | "else" | "done") {
            break;
        }
        it.next();
        let (kind, text) = line.split_once(char::is_whitespace).unwrap_or((line, ""));
        match kind {
            "let" | "var" => {
                let (key, rhs) = text.split_once('=').ok_or("local needs initializer")?;
                let key = key.trim();
                if !name(key)
                    || n.reserved.contains(key)
                    || n.locals.contains_key(key)
                    || matches!(
                        key,
                        "if" | "while"
                            | "for"
                            | "else"
                            | "end"
                            | "done"
                            | "let"
                            | "var"
                            | "accept"
                            | "require"
                            | "ensures"
                            | "old"
                    )
                {
                    return Err("invalid local name".into());
                }
                let mut r = Parser::new(n, rhs)?;
                let e = r.expr(1)?;
                r.end()?;
                let id = n.field.len() + n.locals.len();
                n.locals.insert(key.into(), id);
                if kind == "var" {
                    n.writable.insert(key.into(), id);
                }
                out.push(St::Bind(e))
            }
            "if" => {
                let q = Parser::new(n, text)?.pred()?;
                let yes = block(it, n, post, depth + 1)?;
                let no = if it.next_if_eq(&"else").is_some() {
                    block(it, n, post, depth + 1)?
                } else {
                    vec![]
                };
                if it.next() != Some("end") {
                    return Err("expected end".into());
                }
                out.push(St::If(q, yes, no))
            }
            "for" | "while" => {
                let idx = n.field.len() + n.locals.len();
                let mut binding = None;
                let (pred, bound) = if kind == "for" {
                    let words = text.split_whitespace().collect::<Vec<_>>();
                    let [var, "in", range] = words.as_slice() else {
                        return Err("expected for i in 0..N".into());
                    };
                    if !name(var) || n.reserved.contains(*var) || n.locals.contains_key(*var) {
                        return Err("invalid loop index".into());
                    }
                    let bound = range
                        .strip_prefix("0..")
                        .ok_or("expected 0..N")?
                        .parse::<u64>()
                        .map_err(|_| "invalid for bound")?;
                    n.locals.insert(var.to_string(), idx);
                    binding = Some(*var);
                    ((E::Field(idx, false), "<".into(), E::Num(bound)), bound)
                } else {
                    let (test, limit) = text
                        .rsplit_once(" limit ")
                        .ok_or("while requires limit N")?;
                    (
                        Parser::new(n, test)?.pred()?,
                        limit.trim().parse().map_err(|_| "invalid limit")?,
                    )
                };
                if !(1..=65535).contains(&bound) {
                    return Err("limit must be 1..65535".into());
                }
                if binding.is_none() {
                    n.locals.insert(format!("#{}", idx), idx);
                }
                let inner = block(it, n, post, depth + 1)?;
                n.locals.retain(|_, v| *v != idx);
                if it.next() != Some(if kind == "for" { "done" } else { "end" }) {
                    return Err("incorrect loop terminator".into());
                }
                out.push(St::Loop(pred, bound, inner))
            }
            "require" => out.push(St::Check(Parser::new(n, text)?.pred()?)),
            "ensures" => {
                if depth != 0 {
                    return Err("ensures must be top level".into());
                }
                post.push(Parser::new(n, text)?.pred()?)
            }
            _ => {
                let (k, text) = line
                    .split_once('=')
                    .ok_or_else(|| format!("unsupported statement {line}"))?;
                if let Some(t) = n.types.extra.get(k.trim()) {
                    out.extend(extended::assign(n, k.trim(), text.trim(), t)?);
                    continue;
                }
                let i = *n
                    .field
                    .get(k.trim())
                    .or_else(|| n.writable.get(k.trim()))
                    .ok_or("invalid destination")?;
                let mut r = Parser::new(n, text)?;
                let x = r.expr(1)?;
                r.end()?;
                let max = n.account.slots.get(i).map_or(u64::MAX, |s| s.width.max());
                if let E::Num(v) = &x
                    && *v > max
                {
                    return Err(format!("literal exceeds range of {}", k.trim()));
                }
                out.push(St::Set(i, x, max))
            }
        }
    }
    if depth != 0 && n.field.len() + n.locals.len() > base {
        n.locals.retain(|_, v| *v < base);
        n.writable.retain(|_, v| *v < base);
        out.push(St::Leave(base))
    }
    Ok(out)
}
struct State<'a> {
    i: &'a [u64],
    a: &'a [u64],
    s: Vec<u64>,
}
impl State<'_> {
    fn eval(&self, e: &E) -> Option<u64> {
        match e {
            E::Num(v) => Some(*v),
            E::Index(index, options) => {
                self.eval(options.get(usize::try_from(self.eval(index)?).ok()?)?)
            }
            E::Input(j) => Some(self.i[*j]),
            E::Field(j, b) => Some(if *b { self.a[*j] } else { self.s[*j] }),
            E::Bin(op, l, r) => {
                let x = self.eval(l)?;
                let y = self.eval(r)?;
                match op.as_str() {
                    "+" => x.checked_add(y),
                    "-" => x.checked_sub(y),
                    "*" => x.checked_mul(y),
                    "/" => x.checked_div(y),
                    "%" => x.checked_rem(y),
                    "&" => Some(x & y),
                    "|" => Some(x | y),
                    "^" => Some(x ^ y),
                    "<<" => x.checked_shl(y.try_into().ok()?),
                    ">>" => x.checked_shr(y.try_into().ok()?),
                    _ => None,
                }
            }
        }
    }
    fn test(&self, (a, o, b): &Pred) -> Option<bool> {
        let x = self.eval(a)?;
        let y = self.eval(b)?;
        Some(match o.as_str() {
            "==" => x == y,
            "!=" => x != y,
            "<" => x < y,
            ">" => x > y,
            "<=" => x <= y,
            ">=" => x >= y,
            _ => false,
        })
    }
}
impl Program {
    pub fn interpret(&self, input: &[u64], account: &[u64]) -> Option<Vec<u64>> {
        if !self.inputs.fits(input) || !self.fields.fits(account) {
            return None;
        }
        let mut s = State {
            i: input,
            a: account,
            s: account.to_vec(),
        };
        s.exec(&self.body)?;
        for q in &self.post {
            s.test(q)?.then_some(())?
        }
        s.s.truncate(self.fields.slots.len());
        Some(s.s)
    }
}
impl State<'_> {
    fn exec(&mut self, stmts: &[St]) -> Option<()> {
        for st in stmts {
            match st {
                St::Bind(e) => self.s.push(self.eval(e)?),
                St::Leave(size) => self.s.truncate(*size),
                St::Set(j, e, max) => {
                    let v = self.eval(e)?;
                    if v > *max {
                        return None;
                    }
                    self.s[*j] = v
                }
                St::Check(q) => self.test(q)?.then_some(())?,
                St::If(q, a, b) => self.exec(if self.test(q)? { a } else { b })?,
                St::Loop(q, bound, body) => {
                    let j = self.s.len();
                    self.s.push(0);
                    while self.test(q)? {
                        if self.s[j] >= *bound {
                            return None;
                        }
                        self.exec(body)?;
                        self.s[j] += 1;
                    }
                    self.s.pop();
                }
            }
        }
        Some(())
    }
}

pub fn build(source: &str) -> R<Vec<u8>> {
    if source.trim_start().starts_with("contract ") {
        sbpf::accounts::contract::compile(&effects::Contract::parse(source)?)
    } else {
        parse(source)?.compile()
    }
}

pub fn effect_ir(source: &str) -> R<String> {
    let ir = effects::Contract::parse(source)?;
    sbpf::accounts::contract::compile(&ir)?;
    sbpf::accounts::contract::dump(&ir)
}
