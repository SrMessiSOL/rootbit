"""Reproducible compiler bundle for the static GitHub Pages worker."""
import json
import argparse
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_STORED


def entry(name):
    """Keep the Unix ZIP creator tag used by the Linux distribution on all hosts."""
    info = ZipInfo(name)
    info.create_system = 3
    return info



root=Path(__file__).resolve().parents[1]
modules = (
    '__init__ adaptive blocks bounded checked_wide client codec collections compact compiler composition '
    'dev division effects evaluation features fixture flow fraction fresh frontend groups '
    'interfaces ir language layouts leaf localopt native_facts numeric opt paired precision profile project '
    'quad ranges35 ratio record_views registers registry sbpf scale40 schedule semantics solana terminal '
    'tlv tuned typed_calls typed_ranges verify wide wide_calls wide_facts'
)
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, default=root/'docs/compiler.zip')
with ZipFile(parser.parse_args().output,'w') as bundle:
    for name in modules.split():
        path=f'rb/{name}.py'
        bundle.writestr(entry(path),(root/path).read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry('finance.root'),(root/'compare/full.root').read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("portfolio.root"),(root/"examples/v24/portfolio.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("portfolio.json"),json.dumps(json.loads((root/"examples/v24/portfolio.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
    bundle.writestr(entry("orders.root"),(root/"examples/v27/orders.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("orders.json"),json.dumps(json.loads((root/"examples/v27/orders.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
    bundle.writestr(entry("fees.root"),(root/"examples/v25/fees.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("fees.json"),json.dumps(json.loads((root/"examples/v25/fees.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
    case=json.loads((root/'sdk/rent.json').read_text())[0]
    case.pop('expect',None)
    bundle.writestr(entry('case.json'),json.dumps(case,indent=2),compress_type=ZIP_STORED)
    bundle.writestr(entry("quotes.root"),(root/"examples/v34/quotes.root").read_bytes(),compress_type=ZIP_STORED)
    bundle.writestr(entry("quotes.json"),json.dumps(json.loads((root/"examples/v34/quotes.json").read_text())[0],indent=2),compress_type=ZIP_STORED)
