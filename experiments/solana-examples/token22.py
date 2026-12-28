"""Generate the report only from verified local runs."""
from pathlib import Path
import json,subprocess,sys
from extensions import NAMES
from refunds import PID

def read(stem):
    return json.loads(Path(stem+'-results.json').read_text())

def report():
    rows=read('extension')+read('interface')
    data={(r['operation'],r['case'],r['framework']):r for r in rows}
    if len(data)!=109 or not all(r['match'] for r in rows):raise ValueError('incomplete suite')
    lines=['# Token-2022','',
           f"{len(rows)} LiteSVM transactions across nine topics, including {sum(bool(r['error']) for r in rows)} expected rejections. The mint fixtures compare full bytes, owner and rent including extension records. Supply, token balances and rollback are checked where applicable.",
           '', 'Each cell lists total CU / signed transaction bytes. The fee payer and signers are included. A dash means no aligned case was measured.',
           '', '| Path | Rootbit | Anchor | Pinocchio | Rust |','|---|---:|---:|---:|---:|']
    for op,case in [(name,'success') for name in NAMES+['issue_interface']]+[('guard','disabled'),('guard','enabled')]:
        cells=[]
        for k in ('rootbit','anchor','pinocchio','native'):
            r=data.get((op,case,k))
            cells.append(f"{r['cu']} / {r['tx_bytes']}" if r else '-')
        lines.append('| '+op+' '+case+' | '+' | '.join(cells)+' |')
    lines.extend(['','## Scope','',
        '* Seven mint workflows use two decimals and the same payer as freeze and mint authority. Cases at six decimals are included for the variable-decimal references. Rootbit uses three or four instructions in one atomic transaction, Pinocchio and native use one. Anchor uses two for the default state and interest updates. The Anchor close and delegate examples omit freeze authority and are excluded from these comparisons.',
        '* The fee cap is five whole tokens converted by the Rootbit client. The reference programs compute the cap on chain. The schedule changes from 100 to 1000 basis points. Mint setup does not measure subsequent fee collection.',
        '* CPI Guard uses a preloaded extension and an existing recipient PDA. All three enabled cases require Token-2022 error 42 and unchanged balances. The disabled cases transfer one base unit. Account constraints and logging differ. The basics fixture tests minting only.',
        '* ELF sizes include all instructions in each program. The eleven-route Rootbit bundle and references expose different APIs. See extension-results.json and interface-results.json for hashes, sizes, per-case results and logs.',
        '', '## Escrow profile (classic SPL)',''])
    refund=next(r for r in read('refund') if r['framework']=='rootbit' and r['case']=='success')
    parts=[int(s.split()[3]) for s in refund['logs'] if s.startswith(f'Program {PID} consumed ')]
    assert len(parts)==3 and sum(parts)==refund['cu']
    lines.append(f'Transfer {parts[0]} CU, close vault {parts[1]} CU, retire offer {parts[2]} CU. All three instructions validate the offer and vault addresses. These totals include nested CPIs and cannot isolate PDA cost. Pinocchio uses a single instruction. No validation was removed.')
    lines.extend(['','## Reproduction','', 'Use the pinned checkout and toolchain in README.md. Run the following commands from this directory. The escrow profile reads the separate refund-results.json fixture.','',
    '    python build.py tokens/token-2022/basics/ tokens/token-2022/cpi-guard/ tokens/token-2022/extensions/',
    '    python build.py tokens/token-2022/transfer-hook/hello-world/ tokens/token-2022/transfer-hook/counter/',
    '    python token22.py'])
    hooks=read('hook')
    assert len(hooks)==6 and len({r['sha256'] for r in hooks})==2
    lines.extend(['','## Reference-only transfer hooks','',
        'These six Anchor runs are excluded from Rootbit coverage. Token-2022 calls the hooks from TransferChecked at amounts 1, 50 and 51. The counter logs 8 while the serialized counter remains 7 in each independent fixture. The transfer above 50 succeeds with a warning. See hook-results.json.',
        '', '    python build.py tokens/token-2022/transfer-hook/hello-world/ tokens/token-2022/transfer-hook/counter/',
        '    python hook_reference.py'])
    Path('TOKEN22.md').write_text('\n'.join(lines)+'\n')
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Assertions required')
    for script in ('extensions.py','interfaces22.py','hook_reference.py'):subprocess.run([sys.executable,script],check=True)
    report()
