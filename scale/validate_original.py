from pathlib import Path
import sys,hashlib,csv,statistics
out=Path(sys.argv[1])
if not __debug__:raise RuntimeError("Assertions required")
for name,n in [('original',60),('extended',567),('holdout',822),('varied',822),('invalid',13)]:
 with (out/(name+'.csv')).open() as f:rows=list(csv.DictReader(f))
 assert len(rows)==n and all(r['original']==r['rootbit'] and r.get('changes','[]')=='[]' and r['same_cpi']=='True' for r in rows),name
 print(name,n,sum(r['original']=='ok' for r in rows))
with (out/'original-elf.csv').open('w',newline='') as f:
 w=csv.writer(f,lineterminator='\n')
 w.writerow(('file','bytes','sha256'))
 for name in ['upstream','abi','pool','live-rust','live-anchor']+[f'probe-{s}-{l}' for l in ['rust','anchor'] for s in ['entry','checks','math']]:
    data=(out/(name+'.so')).read_bytes()
    w.writerow([name,len(data),hashlib.sha256(data).hexdigest()])
