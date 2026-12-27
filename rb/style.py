"""Conservative line formatting and local diagnostics for Rootbit sources."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from . import ir, project
from .compiler import Compiler
from .language import Program

TOKENS = re.compile(r'"(?:[^"\\]|\\.)*"|#.*|[^"#\s]+|\S')


def formatted(text):
    lines = []
    depth = 0
    for line in text.splitlines():
        parts = TOKENS.findall(line)
        if not parts:
            if lines and lines[-1]:
                lines.append('')
            continue
        first = parts[0]
        if first in ('else','end','done'):
            depth = max(0,depth-1)
        lines.append('    '*depth+' '.join(parts).rstrip())
        if first in ('if','else','match','for') or (first=='fn' and '=' not in line.split('#')[0]):
            depth += 1
    return '\n'.join(lines).rstrip()+'\n'


def lint(text):
    notes = []
    for number,line in enumerate(text.splitlines(),1):
        if line.rstrip()!=line:
            notes.append((number,'RB101','trailing whitespace'))
        if '\t' in line[:len(line)-len(line.lstrip())]:
            notes.append((number,'RB102','tab indentation'))
        if len(line)>120:
            notes.append((number,'RB103','line exceeds 120 characters'))
    return notes


def run(argv):
    parser = argparse.ArgumentParser(prog='rootbit '+argv[0])
    parser.add_argument('files',nargs='*',type=Path,default=[Path('src/main.root')])
    if argv[0]=='fmt':
        parser.add_argument('--check',action='store_true')
    else:
        parser.add_argument('--json',action='store_true')
    args = parser.parse_args(argv[1:])
    notes = []
    for path in args.files:
        try:
            if path.is_symlink() or not path.is_file() or path.suffix!='.root':
                raise ValueError('expected a regular .root source')
            raw = project.read(path).decode('utf8')
            if argv[0]=='lint':
                notes.extend(dict(file=str(path),line=n,code=c,message=m) for n,c,m in lint(raw))
                Compiler(Program(ir.encode(project.source(path)))).build()
                continue
            new = formatted(raw)
            if raw==new:
                continue
            if args.check:
                notes.append(dict(file=str(path),line=1,code='RB100',message='needs formatting'))
                continue
            if formatted(new)!=new:
                raise ValueError('formatting is not stable')
            if ir.encode(project.source(path))!=ir.encode(project.source(path,text=new)):
                raise ValueError('formatting changed binary IR')
            mode = stat.S_IMODE(path.stat().st_mode)
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
                temp = Path(stream.name)
                try:
                    stream.write(new.encode())
                    stream.close()
                    temp.chmod(mode)
                    os.replace(temp,path)
                finally:
                    temp.unlink(missing_ok=True)
        except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:
            notes.append(dict(file=str(path),line=1,code='RB001',message=str(exc)))
    if getattr(args,'json',False):
        print(json.dumps(notes))
    else:
        for item in notes:
            print('{file}:{line}: {code} {message}'.format(**item))
    return int(bool(notes))
