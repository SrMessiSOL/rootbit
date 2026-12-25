use std::{env, fs};
fn run() -> Result<(), String> {
    let args: Vec<_> = env::args().skip(1).collect();
    let usage = "rootbit-next lower FILE | layout FILE | model FILE | ir FILE | build FILE OUTPUT | run FILE INPUT_CSV ACCOUNT_CSV";
    let source = fs::read_to_string(args.get(1).ok_or(usage)?).map_err(|e| e.to_string())?;
    let typed = std::path::Path::new(&args[1])
        .extension()
        .is_some_and(|s| s == "rbt");
    let source = if typed {
        rootbit_next::frontend::lower(&source)?
    } else {
        source
    };
    if let [cmd, _] = args.as_slice()
        && cmd == "lower"
        && typed
    {
        print!("{source}");
        return Ok(());
    }
    if let [cmd, _, out] = args.as_slice()
        && cmd == "build"
    {
        return fs::write(out, rootbit_next::build(&source)?).map_err(|e| e.to_string());
    }
    if let [cmd, _] = args.as_slice()
        && cmd == "ir"
        && source.trim_start().starts_with("contract ")
    {
        print!("{}", rootbit_next::effect_ir(&source)?);
        return Ok(());
    }
    let p = rootbit_next::parse(&source)?;
    let csv = |x: &str| {
        x.split(',')
            .map(|v| v.parse::<u64>().map_err(|e| e.to_string()))
            .collect::<Result<Vec<_>, _>>()
    };
    match args.as_slice() {
        [cmd, _] if cmd == "model" => println!("{}", p.model()?),
        [cmd, _] if cmd == "layout" => print!("{}", p.layout()),
        [cmd, _] if cmd == "ir" => println!("{}", p.dump_ir()?),
        [cmd, _, i, a] if cmd == "run" => match p.interpret(&csv(i)?, &csv(a)?) {
            Some(v) => println!("{v:?}"),
            None => println!("null"),
        },
        _ => return Err(usage.into()),
    }
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("{e}");
        std::process::exit(1)
    }
}
