"""Run locally against the pinned ELF fixtures. Fail on missing programs or cases."""
from pathlib import Path
import json,sys,subprocess,hashlib
from catalog import projects,topics,linked,revision
from importlib.metadata import version
from carnival import MENU

names=['rootbit','anchor','pinocchio','native']
groups={
 'results.json':78,'toggle-results.json':52,'logging-results.json':28,
 'accounts-results.json':56,'growth-results.json':20,'carnival-results.json':112}
def verify():
    if version('solders')!='0.29.0':raise RuntimeError('Reproduce with solders 0.29.0')
    refs={}
    for project,items in projects.items():
        if not project.startswith('basics/'):continue
        for item in items:
            f=Path('artifacts',project,item['elf'])
            refs[str(f)]=hashlib.sha256(f.read_bytes()).hexdigest()
    if len(refs)!=39:raise ValueError('Expected all 39 upstream ELF artifacts')
    indexed={}
    for path,count in groups.items():
        rows=json.loads(Path(path).read_text())
        if len(rows)!=count:raise ValueError((path,len(rows),count))
        for r in rows:
            key=r['operation'],r['framework'],r['case']
            if key in indexed or not r['match'] or not r['cu']>0:raise ValueError(key)
            if r['framework']!='rootbit':
                for elf in r.get('elf',[r]):
                    if elf['sha256'] not in refs.values():raise ValueError('Stale reference '+str(key))
            indexed[key]=r
    return indexed

def report(rows):
    listing=[('Hello','hello','hello'),('Counter increment','counter','success'),
        ('Account validation','checking','success'),('Create system account','create','success'),
        ('Direct SOL','direct','success'),('SOL via system CPI','cpi','success'),
        ('Hand calls lever','hand','turn_on'),('Lever alone','lever','turn_on'),
        ('Process height','park','pass'),('Profile update','update','success'),
        ('Grow profile','grow','success'),('Close profile','close','success'),
        ('PDA pays rent','fund','success'),('Set favorites','favorites','success'),
        ('Create visits PDA','new_page','success'),('Increment visits','visits','success')]
    listing.extend((name,name,'admit') for _,name,*_ in MENU)
    lines=['# Basics comparison','',
       'Solana Foundation revision '+revision+'. Local LiteSVM, solders 0.29.0, release sBPFv3. No network fees.',
       '',f'{len(rows)} expected outcomes across 14 topics. This includes expected differences and partial ports.',
       'Each cell shows transaction CU / stripped ELF bytes. For Hand the size includes both programs. Shared ELFs appear more than once. Do not sum these columns.',
       '', '| Successful workload | Rootbit | Anchor | Pinocchio | Native Rust |','|---|---:|---:|---:|---:|']
    for label,op,case in listing:
        cells=[]
        for k in names:
            if op=='update' and k in ('native','anchor'):
                cells.append('N/A')
                continue
            r=rows[op,k,case]
            if r['error']:raise ValueError((op,k,case))
            size=r['bytes'] if 'bytes' in r else sum(e['bytes'] for e in (r['elf'] if op=='hand' else r['elf'][1:]))
            cells.append(str(r['cu'])+' / '+str(size))
        lines.append('| '+' | '.join([label,*cells])+' |')
    lines+=['','## Different acceptance behavior','']
    for op,case in sorted({(r['operation'],r['case']) for r in rows.values()}):
        observed={k:rows[op,k,case]['error'] is None for k in names if (op,k,case) in rows}
        if len(set(observed.values()))>1:
            lines.append('- '+op+' / '+case+' | '+', '.join(k+(' accepts' if ok else ' rejects') for k,ok in observed.items()))
    lines+=['','## Limits of the comparison','',
     '- Fixtures adapt discriminators, seeds, funding, account layouts and string encodings. Different validation, logging and initialization work changes CU. No general ranking follows from this table.',
     '- Rootbit checks the visits PDA on increment. Native Rust and Pinocchio increment an unrelated owned account in the wrong-address case. The visits initialization fixtures also differ in stored bump.',
     '- Anchor funds a new account through System CPI. The other rent-payer fixtures debit a program-owned vault. Rootbit uses the Rent sysvar and checks its multiplier. These examples are educational, with no production authorization policy.',
     '- Hand and lever use eight ASCII name bytes on Rootbit. Initialization and formatted name logs are absent. The Anchor decoder accepts a trailing byte. Pinocchio uses raw bytes without a length prefix.',
     '- Greeting compares content and program ID, allowing different ID presentation. Park compares application text with eight ASCII name bytes and ignores Anchor instruction banners.',
     '- The carnival uses compact numeric selectors for ten attractions. Comparisons exclude the native welcome and Anchor instruction banner. Pinocchio omits the inch symbol on height rejection. The roster uses declared ASCII names, not arbitrary user text.',
     '- Favorites covers creation with four fixed hobbies. The Rootbit profile and favorites layouts use fixed widths. Growth adds twelve bytes and covers a prefunded PDA. Shrink, general dynamic Borsh strings, favorites reads and later updates remain outside these cases.',
     '- The growth handler is measured standalone. The update and close handlers are bundled together. Counter initialization is outside the benchmark. See README.md for the original six workloads.',
     '', '## Catalog','',f'{len(topics)} topics, {len(linked)} linked implementation folders, {len(projects)} including the unlisted projects, and {sum(map(len,projects.values()))} cdylib manifests.',
     'The 39 Basics ELFs were built separately. The remaining 41 topics have no measurements in this suite.']
    Path('BASICS.md').write_text('\n'.join(lines)+'\n',encoding='utf8')

if __name__=='__main__':
    if '--check-only' not in sys.argv:
        for script in ('catalog','bench','regress','toggle','log_cases','accounts','growth','carnival'):
            subprocess.run([sys.executable,script+'.py'],check=True)
        subprocess.run([sys.executable,'report.py','--strict'],check=True)
    rows=verify()
    report(rows)
    print(len(rows),'cases verified')
