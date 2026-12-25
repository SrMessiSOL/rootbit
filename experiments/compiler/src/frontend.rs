//! Draft 0.1. Lower typed fields to the existing scalar core.
use super::{R, name};

struct Parser<'a> {
    tokens: Vec<&'a str>,
    pos: usize,
}

impl<'a> Parser<'a> {
    fn new(mut s: &'a str) -> R<Self> {
        if !s.is_ascii() {
            return Err("expected ASCII source".into());
        }
        let mut tokens = Vec::new();
        while !s.is_empty() {
            s = s.trim_start();
            if s.is_empty() {
                break;
            }
            let n = if ["+=", "-=", "==", ">=", "<=", "!="]
                .iter()
                .any(|op| s.starts_with(op))
            {
                2
            } else {
                s.bytes()
                    .take_while(|b| b.is_ascii_alphanumeric() || *b == b'_')
                    .count()
                    .max(1)
            };
            tokens.push(&s[..n]);
            s = &s[n..];
        }
        Ok(Self { tokens, pos: 0 })
    }
    fn next(&mut self) -> R<&'a str> {
        let t = self
            .tokens
            .get(self.pos)
            .ok_or("unexpected end of source")?;
        self.pos += 1;
        Ok(t)
    }
    fn at(&self, t: &str) -> bool {
        self.tokens.get(self.pos) == Some(&t)
    }
    fn expect(&mut self, want: &str) -> R<()> {
        let got = self.next()?;
        if got != want {
            return Err(format!("token {}: expected {want}, found {got}", self.pos));
        }
        Ok(())
    }
    fn id(&mut self) -> R<&'a str> {
        let s = self.next()?;
        if !name(s)
            || matches!(
                s,
                "program" | "account" | "pub" | "fn" | "mut" | "u64" | "require"
            )
        {
            return Err(format!("expected identifier, found {s}"));
        }
        Ok(s)
    }
}

pub fn lower(source: &str) -> R<String> {
    let mut p = Parser::new(source)?;
    p.expect("program")?;
    let _program = p.id()?;
    p.expect("{")?;
    p.expect("account")?;
    let ty = p.id()?;
    p.expect("{")?;
    let mut fields = Vec::new();
    loop {
        let field = p.id()?;
        if fields.contains(&field) || fields.len() >= 64 {
            return Err(format!("duplicate or excess field {field}"));
        }
        fields.push(field);
        p.expect(":")?;
        p.expect("u64")?;
        if p.at("}") {
            break;
        }
        p.expect(",")?;
        if p.at("}") {
            break;
        }
    }
    for t in ["}", "pub", "fn"] {
        p.expect(t)?;
    }
    let entry = p.id()?;
    p.expect("(")?;
    let state = p.id()?;
    for t in [":", "&", "mut", ty, ","] {
        p.expect(t)?;
    }
    let arg = p.id()?;
    if state == arg {
        return Err("duplicate parameter".into());
    }
    for t in [":", "u64", ")", "{"] {
        p.expect(t)?;
    }
    let mut out = format!("program {entry}\ninput {arg}:u64\naccount {state} mut owned");
    for f in &fields {
        out.push_str(&format!(" {f}:u64"));
    }
    out.push('\n');
    if p.at("}") {
        return Err("empty handler".into());
    }
    while !p.at("}") {
        if p.at("require") {
            for t in ["require", "(", arg] {
                p.expect(t)?;
            }
            let cmp = p.next()?;
            if !matches!(cmp, "==" | "!=" | "<" | ">" | "<=" | ">=") {
                return Err("expected comparison".into());
            }
            let value = p
                .next()?
                .parse::<u64>()
                .map_err(|_| "expected u64 literal")?;
            p.expect(")")?;
            out.push_str(&format!("require {arg} {cmp} {value}\n"));
        } else {
            p.expect(state)?;
            p.expect(".")?;
            let field = p.id()?;
            if !fields.contains(&field) {
                return Err(format!("unknown field {field}"));
            }
            let op = match p.next()? {
                "+=" => "+",
                "-=" => "-",
                _ => return Err("expected += or -=".into()),
            };
            p.expect(arg)?;
            out.push_str(&format!("{state}.{field} = {state}.{field} {op} {arg}\n"));
        }
        p.expect(";")?;
    }
    p.expect("}")?;
    p.expect("}")?;
    if p.pos != p.tokens.len() {
        return Err("unexpected trailing tokens".into());
    }
    out.push_str("accept\n");
    super::parse(&out)?;
    Ok(out)
}

