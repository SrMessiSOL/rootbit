from catalog import topics,projects,Path,json
from collections import Counter
import sys
from importlib.metadata import version
results=json.loads(Path('results.json').read_text())
names=['rootbit','anchor','pinocchio','native']
print({k:len(set(t['references'][k] for t in topics if k in t['references'])) for k in names})
lines=['# Solana example measurements','','Local LiteSVM / solders '+version('solders')+' / sBPFv3','',
'Cells show successful transaction CU / stripped program bytes. The two transfer rows share one binary. Close and update also share a binary. Reference programs can include additional instructions. Do not add sizes or rank frameworks. A dash means no measurement.','','| Operation | '+' | '.join(names)+' |','|---|---:|---:|---:|---:|']
missing=[]
expected={'counter':2,'checking':4,'cpi':4,'direct':4,'close':3,'update':5}
if {r['operation'] for r in results}!=set(expected):sys.exit('Incomplete operation list')
if len(results)!=len({(r['framework'],r['operation'],r['case']) for r in results}):sys.exit('Duplicate cases')
for op in dict.fromkeys(r['operation'] for r in results):
 cells=[]
 for k in names:
  rows=[r for r in results if r['operation']==op and r['framework']==k]
  success=[r for r in rows if r['case']=='success']
  if op=='update' and k in ('anchor','native'):
   cells.append('N/A')
  elif not success or len(rows)!=expected[op]:
   missing.append((op,k))
   cells.append('-')
  elif not all(r['match'] for r in rows):cells.append('review')
  else:
   r,=success
   cells.append(str(r['cu'])+' / '+str(r['bytes']))
 lines.append('| '+op+' | '+' | '.join(cells)+' |')
lines+=['',str(sum(r['match'] for r in results))+' / '+str(len(results))+' expected outcomes. Includes expected differences.','',
'## Observed differences','']
for op,case in dict.fromkeys((r['operation'],r['case']) for r in results):
 rows=[r for r in results if (r['operation'],r['case'])==(op,case)]
 if len({r['error'] is None for r in rows})>1:
  lines.append('- '+op+' / '+case+' - '+', '.join(r['framework']+(' rejects' if r['error'] else ' accepts') for r in rows))
lines+=['','Exact errors and log messages are retained in results.json. These checks compare state and acceptance, not full ABI or log equivalence.']
Path('REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
print('\n'.join(lines[6:13]))
if missing and '--strict' in sys.argv:sys.exit('Missing references: '+str(missing))
if not all(r['match'] for r in results):sys.exit('Unexpected result')
