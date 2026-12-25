//! Export elaborated core and SSA, without copying backend addresses or opcodes.
//! Only compiler-generated operators and numeric identifiers enter the JSON.
use super::*;
fn list<T>(xs: &[T], f: impl Fn(&T) -> String) -> String {
    format!("[{}]", xs.iter().map(f).collect::<Vec<_>>().join(","))
}
fn expr(e: &E) -> String {
    match e {
        E::Num(v) => format!(r#"["lit",{v}]"#),
        E::Input(i) => format!(r#"["in",{i}]"#),
        E::Field(i, old) => format!(r#"["get",{i},{old}]"#),
        E::Index(i, vs) => format!(r#"["pick",{},{}]"#, expr(i), list(vs, expr)),
        E::Bin(o, a, b) => format!(r#"["bin",{o:?},{},{}]"#, expr(a), expr(b)),
    }
}
fn pred((a, o, b): &Pred) -> String {
    format!("[{o:?},{},{}]", expr(a), expr(b))
}
fn stmt(s: &St) -> String {
    match s {
        St::Bind(e) => format!(r#"["bind",{}]"#, expr(e)),
        St::Leave(i) => format!(r#"["leave",{i}]"#),
        St::Set(i, e, max) => format!(r#"["set",{i},{},{max}]"#, expr(e)),
        St::Check(q) => format!(r#"["check",{}]"#, pred(q)),
        St::If(q, a, b) => format!(r#"["if",{},{},{}]"#, pred(q), list(a, stmt), list(b, stmt)),
        St::Loop(q, n, b) => format!(r#"["loop",{},{n},{}]"#, pred(q), list(b, stmt)),
    }
}
fn op(o: &Op) -> String {
    match o {
        Op::Original(i) => format!(r#"["old",{i}]"#),
        Op::Input(i) => format!(r#"["in",{i}]"#),
        Op::Literal(v) => format!(r#"["lit",{v}]"#),
        Op::Binary(o, a, b) => format!(r#"["bin",{o:?},{a},{b}]"#),
        Op::Guard(o, a, b) => format!(r#"["guard",{o:?},{a},{b}]"#),
        Op::Pick(i, vs) => format!(r#"["pick",{i},{vs:?}]"#),
        Op::Param => r#"["param"]"#.into(),
        _ => unreachable!("scalar graph has no CPI effects"),
    }
}
fn block(b: &Block) -> String {
    let term = match b.term.as_ref().expect("validated graph") {
        Term::Return(v) => format!(r#"["return",{v:?}]"#),
        Term::Jump(t, v) => format!(r#"["jump",{t},{v:?}]"#),
        Term::Branch(o, a, b, t, f) => format!(r#"["branch",{o:?},{a},{b},{t},{f}]"#),
    };
    format!("[{:?},{:?},{term}]", b.params, b.defs)
}
impl Program {
    pub fn model(&self) -> R<String> {
        if self.init.is_some() || self.trailing {
            return Err("model requires fixed ABI without initialization".into());
        }
        let ir = self.graph()?;
        let widths = |l: &Layout| list(&l.slots, |s| s.width.bytes().to_string());
        Ok(format!(
            r#"{{"version":1,"inputs":{},"fields":{},"ip":{:?},"fp":{:?},"accounts":{},"body":{},"post":{},"ops":{},"blocks":{}}}"#,
            widths(&self.inputs),
            widths(&self.fields),
            self.inputs.prefix,
            self.fields.prefix,
            list(&self.regions, |r| format!(
                "[{},{},{}]",
                r.start, r.len, r.signer
            )),
            list(&self.body, stmt),
            list(&self.post, pred),
            list(&ir.ops, op),
            list(&ir.blocks, block)
        ))
    }
}
