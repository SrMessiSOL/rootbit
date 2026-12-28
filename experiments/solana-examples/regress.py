"""Check every measured case, including rejections, against the compiler baseline."""
import json
from pathlib import Path
def read(name):
 rows=json.loads(Path(name).read_text())
 indexed={(x['operation'],x['framework'],x['case']):x for x in rows}
 assert len(rows)==len(indexed)==78
 return indexed
a,b=read('baseline.json'),read('results.json')
assert a.keys()==b.keys()
for key,x in a.items():
 y=b[key]
 assert x['match'] and y['match'] and x['error']==y['error'],key
 assert y['cu']<=x['cu'] and y['bytes']<=x['bytes'],key
 if key[1]!='rootbit':
  assert x==y,key
 elif key[2]=='success':
  print(key[0],x['bytes'],y['bytes'],x['cu'],y['cu'])
