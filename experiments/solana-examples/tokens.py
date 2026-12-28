"""Rebuild isolated VM measurements and verify the recorded compiler baseline."""
from pathlib import Path
import json, subprocess, sys
from catalog import projects

def read(filename):
    return json.loads(Path(filename+'.json').read_text())

def check_pda():
    actual={(suite,row['operation'],row['case']):row
            for suite in ('accounts','spl','refund') for row in read(suite+'-results')
            if row['framework']=='rootbit'}
    baseline=read('pda-baseline')
    for suite,op,case,cu,size,error in baseline:
        row=actual[suite,op,case]
        if not (row['match'] and row['error']==error and row['cu']<=cu and row['bytes']<=size):
            raise ValueError((suite,op,case,row))
    return len(baseline)

def report():
    count=check_pda()
    rows=sum((read(name+'-results') for name in ('spl','refund','apps')),[])
    lookup={(r['operation'],r['case'],r['framework']):r for r in rows}
    if len(lookup)!=len(rows) or not all(r['match'] for r in rows):
        raise ValueError('Duplicate or failed token cases')
    lines=['# Tokens on LiteSVM','',
        f'{len(rows)} transaction runs including {sum(r["error"] is not None for r in rows)} expected rejections. Selected paths across nine topics. No complete NFT lifecycle or claim proof is measured.',
        '', '## Successful transactions','',
        'Each cell gives transaction CU / stripped program bytes. A dash means unmeasured. Bundled code is counted in full. ELF sizes include different operations across programs and cannot establish language-level size rankings.',
        '', '| Operation | Rootbit | Anchor | Pinocchio | Native Rust |','|---|---:|---:|---:|---:|']
    for (op,case,k),r in lookup.items():
        if k!='rootbit' or case not in ('success','cold','idempotent'):continue
        cells=[]
        for fw in ('rootbit','anchor','pinocchio','native'):
            ref=lookup.get((op,case,fw))
            if ref and ref['error']:raise ValueError(ref)
            cells.append(f"{ref['cu']} / {ref['bytes']}" if ref else '-')
        lines.append('| '+op+' '+case+' | '+' | '.join(cells)+' |')
    lines.extend(['','## What the rows measure','',
        '* create allocates and initializes a classic mint. Rootbit uses two atomic instructions. Pinocchio allows a separate signing payer and an unsigned mint authority.',
        '* issue and transfer use 42 whole tokens at six decimals. Anchor accepts whole units. Rootbit accepts atomic amounts. The success row assumes an existing destination, with Rootbit checking mint and owner only. The idempotent row adds an ATA instruction for Rootbit and repeats the original reference calls. The cold row includes creation and checks rent, fees and balances. For cold issue the fee payer receives the tokens because native creates its own ATA. PDA derivation cost varies with the addresses.',
        '* authority creates a mint authority PDA. admin_mint uses a self-authorized mint, an admin config, nine decimals and an existing or newly created ATA. mint_one only issues one zero-decimal unit. No Metaplex metadata, master edition or enforced uniqueness.',
        '* refund releases escrow, closes the vault and retires the offer. Rootbit uses three instructions in a single transaction. It also tests rollback on the third instruction. Offer creation and exchange remain open.',
        '* amm creates the configuration only. amend replaces a tree root before claims. delegate performs an authority transfer only. Swaps, proof-based claims and external signature flows remain open.',
        '* fundraiser initializes a campaign and an empty vault in one transaction. Rootbit creates the ATA first. Threshold cases use 3 raised to mint decimals at 0, 6 and 9. Contributions and withdrawals remain open.',
        '', 'Existing implementations differ in logging, account constraints, transaction structure and instruction encoding. State assertions cover the selected fixtures. A matching rejection means the expected acceptance status and state effects, not identical error codes across languages.',
        '', '## Compiler regression check','',
        f'{count} Rootbit fixtures compared to compiler 748bfb0 with unchanged outcomes and no CU or ELF increases. pda-baseline.json stores suite, operation, case, CU, bytes and error. The baseline predates cold and idempotent rows.',
        '', '## Reproduce','',
        'Use the pinned checkout and tools from README.md. Build the following catalog prefixes with python build.py, then run python basics.py and python tokens.py from this directory. The JSON files retain ELF hashes, transaction logs and errors.','',
        *['    '+p for p in projects if p.startswith('tokens/') and '/token-2022/' not in p]])
    Path('TOKENS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(lines[2])

if __name__=='__main__':
    if not __debug__:raise RuntimeError('Run with assertions enabled')
    for script in ('spl_cases.py','refunds.py','token_apps.py'):
        subprocess.run([sys.executable,script],check=True)
    report()
