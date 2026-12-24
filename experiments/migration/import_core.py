"""Strict experimental Rust value-kernel importer. No Rust code is executed."""
import argparse
import json
import re
from pathlib import Path

WIDTHS = {"u8","u16","u32","u64"}
OPS = {"checked_add":"+","checked_sub":"-","checked_mul":"*","checked_div":"/","checked_rem":"%"}

def need(ok, why):
    if not ok:
        raise ValueError(why)

class Parser:
    def __init__(self, text):
        self.tokens = re.findall(r'[a-zA-Z_][a-zA-Z_0-9]*|->|[^\s]',text)
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos<len(self.tokens) else ""

    def take(self, expected=None):
        x=self.peek()
        need(x and (expected is None or x==expected),f"token {self.pos}: expected {expected}, found {x!r}")
        self.pos+=1
        return x

    def ident(self):
        x=self.take()
        need(re.fullmatch('[A-Za-z_][A-Za-z0-9_]*',x),f"identifier expected: {x}")
        return x

    def public(self,kind):
        if self.peek()=="pub":
            self.take()
        self.take(kind)

    def field(self):
        key=self.ident()
        self.take(":")
        ty=self.take()
        need(ty in WIDTHS,f"unsupported type {ty}")
        return key,ty

    def parse(self):
        self.public("struct")
        ty=self.ident()
        self.take("{")
        fields={}
        while self.peek()!="}":
            if self.peek()=="pub":
                self.take()
            key,t=self.field()
            need(key not in fields,"duplicate field")
            fields[key]=t
            if self.peek()!="}":
                self.take(",")
        self.take("}")
        self.public("fn")
        fn=self.ident()
        self.take("(")
        self.take("mut")
        state=self.ident()
        self.take(":")
        self.take(ty)
        args={}
        while self.peek()==",":
            self.take()
            if self.peek()==")":
                break
            key,t=self.field()
            need(key not in args and key!=state,"duplicate argument")
            args[key]=t
        for tok in [")","->","Option","<",ty,">","{"]:
            self.take(tok)
        need(fields and args,"expected state fields and instruction arguments")
        body=[]
        while self.peek()==state:
            self.take()
            self.take(".")
            dst=self.ident()
            self.take("=")
            left,t=self.operand(state,fields,args)
            need(fields.get(dst)==t,"destination type mismatch")
            if self.peek()==".":
                self.take()
                op=self.ident()
                need(op in OPS,f"unsupported method {op}")
                self.take("(")
                right,rt=self.operand(state,fields,args)
                need(rt==t,"operand type mismatch")
                for tok in [")","?"]:
                    self.take(tok)
                left=f"{left} {OPS[op]} {right}"
            self.take(";")
            body.append(f"{state}.{dst} = {left}")
        for tok in ["Some","(",state,")","}"]:
            self.take(tok)
        need(not self.peek() and body,"unsupported trailing Rust or empty handler")
        return fn,state,ty,fields,args,body

    def operand(self,state,fields,args):
        x=self.ident()
        if x==state:
            self.take(".")
            k=self.ident()
            need(k in fields,f"unknown field {k}")
            return f"{state}.{k}",fields[k]
        need(x in args,f"unknown argument {x}")
        return x,args[x]

def unique(items,name):
    matches=[x for x in items if x["name"]==name]
    need(len(matches)==1,f"expected one IDL entry for {name}")
    return matches[0]

def disc(x):
    d=x["discriminator"]
    need(isinstance(d,list) and 1<=len(d)<=32 and all(type(v) is int and 0<=v<=255 for v in d),"invalid discriminator")
    return bytes(d).hex()

def bind(idl,fn,state,ty,fields,args):
    ix=unique(idl["instructions"],fn)
    need(len(idl["instructions"])==1,"only a single instruction is supported")
    need(set(ix)<= {"name","accounts","args","discriminator","docs"},"unsupported instruction metadata")
    need(ix["accounts"]==[{"name":state,"writable":True}] and ix["accounts"][0]["writable"] is True,"expected one writable account without additional constraints")
    account=unique(idl["accounts"],ty)
    definition=unique(idl["types"],ty)
    need(set(definition)<={"name","type","docs","serialization"} and definition.get("serialization","borsh")=="borsh","unsupported account representation")
    def entries(items):
        return [{"name":k,"type":v} for k,v in items.items()]
    need(ix["args"]==entries(args),"instruction arguments mismatch")
    need(definition["type"]=={"kind":"struct","fields":entries(fields)},"account fields mismatch")
    return "prefix "+disc(ix)+" "+disc(account)

def translate(source,idl=None):
    fn,state,ty,fields,args,body=Parser(source).parse()
    def decl(items):
        return " ".join(f"{k}:{v}" for k,v in items.items())
    lines=[f"program {fn}","input "+decl(args),f"account {state} mut owned "+decl(fields)]
    if idl is not None:
        lines.append(bind(idl,fn,state,ty,fields,args))
    return "\n".join(lines+body+["accept",""])

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("--idl",type=Path)
    opts=cli.parse_args()
    try:
        print(translate(opts.source.read_text(encoding="utf8"),json.loads(opts.idl.read_text(encoding="utf8")) if opts.idl else None),end="")
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as e:
        cli.error(str(e))
