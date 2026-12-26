"""Single-line Solana library calls, expanded before normal account validation."""
import re
from .language import SPL, SPL22

TRANSFER = ('program','source','mint','destination','authority','amount','decimals')
SUPPLY = ('program','mint','wallet','authority','amount','decimals')

FORMS={
    'token2022_program':(('program',),'callee {program} "'+SPL22+'"'),
    'spl_transfer_checked':(TRANSFER,
        'transfer_checked({program},{source},{mint},{destination},{authority},{amount},{decimals})'),
    'token2022_transfer_checked':(TRANSFER+('fee',),
        'transfer_fee_checked({program},{source},{mint},{destination},{authority},{amount},{decimals},{fee})'),
    'token2022_mint_checked':(SUPPLY,
        'mint_to_checked({program},{mint},{wallet},{authority},{amount},{decimals})'),
    'token2022_burn_checked':(SUPPLY,
        'burn_checked({program},{mint},{wallet},{authority},{amount},{decimals})'),
    'custody_state':(('state',),'account {state} mut owned kind:u64 authority:pubkey value:u64 custody:pubkey recipient:pubkey'),
    'token_program':(('program',),'callee {program} "'+SPL+'"'),
    'authority_pda':(('state','domain','authority'),'pda {state} = ["{domain}", {authority}.key]'),
    'token_transfer':(('program','source','destination','authority','amount'),
                      'invoke({program}, [write({source}), write({destination}), sign({authority})], [u8(3), u64({amount})])'),
}


def expand(text):
    result=[]
    targets={}
    for i,line in enumerate(text.splitlines(),1):
        code=line.split('#',1)[0].strip()
        if code.startswith('solana.') and '(' in code:
            call=re.fullmatch(r'solana\.(\w+)\(([^()]*)\)',code)
            if not call or call[1] not in FORMS:
                raise ValueError(f'line {i}: unknown Solana library call')
            names,template=FORMS[call[1]]
            args=[s.strip() for s in call[2].split(',')]
            if len(args)!=len(names) or not all(re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]*',s) for s in args):
                raise ValueError(f'line {i}: expected identifiers for '+', '.join(names))
            params=dict(zip(names,args))
            if len(params.get('domain',''))>32:
                raise ValueError(f'line {i}: PDA seed exceeds 32 bytes')
            if call[1].endswith('_checked'):
                classic=call[1]=='spl_transfer_checked'
                if targets.get(params['program']) != (SPL if classic else SPL22):
                    raise ValueError(f'line {i}: token program mismatch')
                if 'source' in params and params['source']==params['destination']:
                    raise ValueError(f'line {i}: distinct token accounts required')
                if 'fee' in params:
                    result.append('require {fee} <= {amount}'.format(**params))
            line=template.format(**params)
        target=re.fullmatch(r'callee\s+(\w+)\s+"([^"]+)"',line.split('#',1)[0].strip())
        if target:
            targets[target[1]]=target[2]
        result.append(line)
    return '\n'.join(result)
