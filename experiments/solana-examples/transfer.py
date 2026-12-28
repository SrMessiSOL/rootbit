from rb.dispatch import bundle
from pathlib import Path
def link(routes):
 return bundle([(tag,Path(name+'.root').read_text()) for tag,name in routes],register_alloc=True,typed_ranges=True,compact_math=True,decode_first=True)
def transfer():
 return link([(0,'cpi'),(1,'direct')])
def lifecycle():
 return link([(1,'update'),(4,'close')])
