from pathlib import Path
from rb.dispatch import bundle
from rb.compiler import compile_program
from rb.ir import encode
def token_bundle():
 return bundle([(i,Path('tokens',p+'.root').read_text()) for i,p in enumerate(['allocate','initialize','issue','send','authority','mint_one'])],decode_first=True,typed_ranges=True,register_alloc=True,compact_math=True)
if __name__=='__main__':
 for p in Path('tokens').glob('*.root'):
  try:print(p,len(compile_program(encode(p.read_text()))[0]))
  except Exception as e:print(p,e)
 print(len(token_bundle()))
