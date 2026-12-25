"""Client code generation from the action ABI. No application-specific rules."""
from pathlib import Path
import json

from .actions import build


def emit(directory, actions):
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    elf, abi = build(actions)
    (out / "program.so").write_bytes(elf)
    (out / "abi.json").write_text(json.dumps(abi, indent=2) + "\n")
    js = Path(__file__).with_name("actions.mjs").read_text()
    (out / "client.mjs").write_text("export const abi = " + json.dumps(abi) + ";\n" + js)
    ts = ['import {plan} from "./client.mjs";']
    rust = [
        'pub type Key = [u8; 32];',
        'pub struct Meta { pub key: Key, pub signer: bool, pub writable: bool }',
        'pub struct Plan { pub keys: Vec<Meta>, pub data: Vec<u8> }'
    ]
    for op in abi["operations"]:
        name, roles, params = op["name"], op["accounts"], op["inputs"]
        names = [r["name"] for r in roles]
        prop = ", ".join(f'{k}: string' for k in names)
        args = ", ".join(f'{p["name"]}: bigint' for p in params)
        ts.append(f'export function ix_{name}(accounts: {{{prop}}}, args: {{{args}}}) {{')
        ts.append(f'  return plan("{name}", accounts, args);\n}}')
        par = [f'key_{k}: Key' for k in names] + [f'arg_{p["name"]}: {p["kind"]}' for p in params]
        rust.append(f'pub fn ix_{name}({", ".join(par)}) -> Result<Plan, &\'static str> {{')
        rust.append('    let keys = vec![')
        for role in roles:
            flag = str(role["signer"]).lower()
            writable = str(role["access"] == "write").lower()
            rust.append(f'        Meta {{ key: key_{role["name"]}, signer: {flag}, writable: {writable} }},')
        rust.extend(['    ];', '    for (i, a) in keys.iter().enumerate() {',
                     '        if keys[..i].iter().any(|b| a.key == b.key) { return Err("duplicate"); }',
                     '    }', f'    let mut data = vec![{op["tag"]}u8];'])
        for p in params:
            rust.append(f'    data.extend_from_slice(&arg_{p["name"]}.to_le_bytes());')
        rust.append('    Ok(Plan { keys, data })\n}')
    (out / "client.rs").write_text("\n".join(rust) + "\n")
    (out / "typed.mts").write_text("\n".join(ts) + "\n")
    (out / "client.d.mts").write_text(
        'export function plan(name:string, accounts:Record<string,string>, args:Record<string,bigint>): '
        '{keys: {pubkey:string,isSigner:boolean,isWritable:boolean}[],data:Uint8Array};\n')


if __name__ == "__main__":
    import sys
    from .orders import actions
    emit(sys.argv[1], actions)
