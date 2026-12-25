"""Import one direct assignment from a constrained Anchor tutorial module.
This is a source adapter for differential testing, not an authorization check.
"""
import argparse
import json
import re
from pathlib import Path
from import_core import need, unique, disc, WIDTHS

def import_assignment(source,idl,handler, *, trailing=False, anchor8=False):
    need(re.fullmatch(r"[A-Za-z_]\w*",handler,re.ASCII),"bad handler name")
    need(source.isascii() and "//" not in source and "/*" not in source,"unsupported lexical form")
    ix=unique(idl["instructions"],handler)
    need(len(ix["accounts"])==1 and len(ix["args"])==1,"requires one account and one argument")
    acct=ix["accounts"][0]
    need(acct=={"name":acct["name"],"writable":True} and acct["writable"] is True,"unsupported account constraints")
    pat=r"pub\s+fn\s+"+handler+r"\s*\(\s*(\w+)\s*:\s*Context\s*<(\w+)>\s*,\s*(\w+)\s*:\s*(\w+)\s*\)\s*->\s*Result<\(\)>\s*\{([^{}]*)\}"
    matches=re.findall(pat,source)
    need(len(matches)==1,"unsupported handler signature or body")
    ctx,context,arg,width,body=matches[0]
    need(width in WIDTHS and ix["args"]==[{"name":arg,"type":width}],"argument mismatch")
    assignment=re.fullmatch(r"\s*let\s+(\w+)\s*=\s*&mut\s+"+ctx+r"\.accounts\.(\w+)\s*;\s*\1\.(\w+)\s*=\s*"+arg+r"\s*;\s*Ok\(\(\)\)\s*",body)
    need(assignment,"expected one direct assignment and Ok(())")
    alias,state,field=assignment.groups()
    need(state==acct["name"] and alias!=arg,"account or argument mismatch")
    ctx_pat=r"#\[derive\(Accounts\)\]\s*pub\s+struct\s+"+context+r"<'info>\s*\{\s*#\[account\(mut\)\]\s*pub\s+"+state+r"\s*:\s*Account<'info,\s*(\w+)>,?\s*\}"
    types=re.findall(ctx_pat,source)
    need(len(types)==1,"unsupported context or constraints")
    ty=types[0]
    layout=r"#\[account\]\s*pub\s+struct\s+"+ty+r"\s*\{\s*pub\s+"+field+r"\s*:\s*"+width+r"\s*,?\s*\}"
    need(len(re.findall(layout,source))==1,"unsupported account layout")
    need(unique(idl["types"],ty)=={"name":ty,"type":{"kind":"struct","fields":[{"name":field,"type":width}]}},"layout mismatch")
    need(re.findall(r'declare_id!\("(\w+)"\)',source)==[idl["address"]],"program ID mismatch")
    need(not (anchor8 and trailing), "choose one ABI policy")
    policy = "abi anchor8\n" if anchor8 else "abi trailing\n" if trailing else ""
    return (f"program {handler}\ninput {arg}:{width}\naccount {state} mut owned {field}:{width}\n"
            f"prefix {disc(ix)} {disc(unique(idl['accounts'],ty))}\n{policy}{state}.{field} = {arg}\naccept\n")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("idl",type=Path)
    cli.add_argument("handler")
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--anchor8", action="store_true", help="Eight-byte dispatch and account validation errors")
    modes.add_argument("--trailing", action="store_true", help="Allow trailing instruction and account bytes")
    a=cli.parse_args()
    print(import_assignment(a.source.read_text(),json.loads(a.idl.read_text()),a.handler, trailing=a.trailing, anchor8=a.anchor8),end="")
