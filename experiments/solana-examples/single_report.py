"""Summarize checked measurements without adding overlapping suites."""
import hashlib,json
from pathlib import Path
from catalog import projects

def read(name):
    return json.loads(Path(name+'-results.json').read_text())

def report():
    records=[]
    for key,items in projects.items():
        for item in items:
            elf=Path('artifacts',key,item['elf']).read_bytes()
            records.append(dict(manifest=item['manifest'],size=len(elf),sha256=hashlib.sha256(elf).hexdigest()))
    assert len(records)==len({r['sha256'] for r in records})==86
    Path('reference-hashes.json').write_text(json.dumps(records,indent=2))
    rows=read('once')
    assert len(rows)==111 and all(r['match'] for r in rows)
    matches={(r['operation'],r['framework'],r['case']):r for r in rows}
    assert len(matches)==len(rows)
    lines=['# Single-instruction comparison and remaining catalog coverage','',
           'The pinned checkout built 86 distinct reference ELFs. These are local LiteSVM execution fixtures. A built reference does not imply a complete Rootbit port.',
           '', '## One instruction per transaction','',
           'Cells are transaction CU / signed bytes. Each successful sample uses the same account state and amount across the compared implementations. Two-decimal mints are shown. Six-decimal and failure cases are in once-results.json. The 111 runs include previous versions and references.',
           '', '| Workload | Rootbit two instructions | Rootbit one instruction | Pinocchio |','|---|---:|---:|---:|']
    for op in dict.fromkeys(r['operation'] for r in rows):
        cells=[]
        for fw in ('chained','once','pinocchio'):
            r=matches.get((op,fw,'success'))
            if r:assert not r['error'] and r['instructions']==(2 if fw=='chained' else 1)
            cells.append(f"{r['cu']} / {r['tx_bytes']}" if r else '-')
        lines.append('| '+op+' | '+' | '.join(cells)+' |')
    lines+=['','## Stripped program sizes','',
            '| Workload | Two instructions | One instruction | Pinocchio |','|---|---:|---:|---:|']
    for op,label in [('multiple','Seven mint routes'),('immutable_owner','Two account routes'),('refund','Escrow refund')]:
        lines.append('| '+label+' | '+' | '.join(str(matches.get((op,k,'success'),{}).get('bytes','-')) for k in ('chained','once','pinocchio'))+' |')
    lines+=['',
        'The two Rootbit bundles for mints and accounts are separate deployments. Pinocchio includes all nine operations together. Its escrow program also supports other instructions. Binary size is not normalized for surface area.',
        '', 'Checked System CreateAccount now supports a bounded constant allocation followed by a pinned Token-2022 setup call. Rootbit checks the resulting data length and owner and reloads the dynamic length for CPI. Examples opt into this sequence explicitly. Rootbit receives role keys and the fee cap as inputs. Pinocchio calculates the fee cap on chain.',
        '', 'Refund validates the live token balance before CloseAccount and requires zero lamports and zero data length after it, then retires the same authorized PDA. close_denied requires a successful token transfer followed by a failed close and exact rollback. The two-instruction baseline also remains available.',
        '', '## Additional paths','',
        '| Topic and operation | Rootbit CU | Reference CU | Scope |','|---|---:|---:|---|']
    extra=read('more')+read('price')
    assert len(extra)==58 and all(r.get('match',True) for r in extra)
    for op,label,scope in [
        ('rate','Rate limit, initialize','Two buckets and ATA. Rootbit creates the ATA in a separate instruction.'),
        ('cancel','Timelock, cancel','Rootbit additionally validates the proposal PDA using an input index.'),
        ('group','Token group pointer','Self-authorized group pointer initialization.'),
        ('metadata','On-chain mint metadata','Fixed field lengths. Rootbit uses a second Token-2022 instruction.'),
        ('lock','World Cup, lock','State transition only. Pinocchio emits a self-CPI event.'),
        ('withdraw','Gacha, settled fee withdrawal','Preserves rent and pending pulls. Rootbit omits the event CPI.'),
        ('price','Pyth, read price','Synthetic full and partial updates. Numeric fields logged as raw words. Anchor also logs the feed ID. No price-consumption policy.')]:
        a,b=[r for r in extra if r.get('operation','price')==op and r['case'] in ('success','full')]
        assert a['framework']=='rootbit' and not a['error'] and not b['error']
        lines.append(f"| {label} | {a['cu']} | {b['framework']} {b['cu']} | {scope} |")
    lines+=['','## Additional interoperability checks, excluded from performance comparisons','',
        '* cNFT Burn, cNFT Vault and Cutils. Twelve traces with two proof accounts and two nonce values compare the invoked program, ordered account keys and exact payload against Anchor, including downstream error propagation. Rootbit uses an additional checked asset PDA in Verify. A success/error observer replaces Bubblegum and SPL Compression. No real proof, ownership transition, downstream privileges or burn is established.',
        '* BN254 and BLS12-381. Two valid G2 additions using the public generator constants return byte-identical output to Pinocchio. Both short messages are rejected with different error codes. The experiment links an SDK syscall adapter to a checked Rootbit entry point. It is not a general curve API in the language.',
        '* Migration. Two fixed three-signer examples execute the original Pinocchio multisig verifiers both directly and through Rootbit CPI adapters. The exact payload is checked. This tests interoperability, not a replacement verifier or an independent performance comparison. Groth16 and Poseidon variants are only built.',
        '', '## Reproduction','',
        'Use the pinned setup in README.md. From this directory, with a clean disposable upstream checkout, build all reference projects. The vector generator uses only published test inputs. Never reuse the example keys.','',
        '    python build.py basics/ tokens/ security/ games/ compression/ oracles/ cryptography/',
        '    npm install --prefix ./artifacts/vectors --no-audit --no-fund --ignore-scripts @noble/curves@2.2.0',
        '    node vector.mjs > artifacts/vector.hex',
        '    python once.py',
        '    python more_cases.py',
        '    python price_cases.py',
        '    python compressed.py',
        '    python curve_cases.py',
        '    python migration.py',
        '    python single_report.py','',
        'Use assertions-enabled Python. Do not add overlapping run counts to the previous suites. See reference-hashes.json for the exact local build inventory.']
    Path('SINGLE.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':
    if not __debug__:raise RuntimeError('Run with assertions enabled')
    report()
