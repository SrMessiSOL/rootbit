"""Rootbit ABI and ES module generation from the checked program."""
import ast
import json


class UnsupportedClient(ValueError):
    """The program is valid but its account list has no ABI 1 client."""


def base58(raw):
    n = int.from_bytes(raw, 'big')
    out = ''
    alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    while n:
        n, r = divmod(n, 58)
        out = alphabet[r] + out
    return '1' * (len(raw) - len(raw.lstrip(b'\0'))) + out

def interface(program,metadata=None):
    # ABI 1 enumerates fixed, distinct metas. An incomplete list changes
    # the instruction even when the individual fields all serialize.
    if program.remaining is not None:
        raise UnsupportedClient("rootbit-abi-1 cannot represent remaining accounts")
    if any(a.alias is not None for a in program.accounts.values()):
        raise UnsupportedClient("rootbit-abi-1 cannot represent alias accounts")
    def layout(fields, base=0):
        return [dict(name=k, offset=offset-base, type=t) for k,(offset,t) in fields.items()]
    accounts = []
    fixed_keys = set()
    for a in program.accounts.values():
        fixed = a.target if a.target is not None else a.pinned
        address = base58(fixed) if fixed is not None else None
        if 'clockvar' in a.flags:
            address = 'SysvarC1ock11111111111111111111111111111111'
        if 'rentvar' in a.flags:
            address = 'SysvarRent111111111111111111111111111111111'
        if address is not None:
            # Repeated checked callees use the VM's short duplicate record.
            if address in fixed_keys:
                raise UnsupportedClient("rootbit-abi-1 cannot represent duplicate fixed accounts")
            fixed_keys.add(address)
        # The handler's runtime_data policy does not change requested privileges.
        accounts.append(dict(name=a.name, signer='signer' in a.flags,
                             writable='mut' in a.flags, flags=sorted(a.flags - {'runtime_data'}),
                             address=address, size=a.size, fields=layout(a.fields,88)))
    extra={k:v for k,v in (metadata or {}).items() if v}
    if 'enumFields' in extra:
        extra['enumFields']={k:v for k,v in extra['enumFields'].items()
                             if '.' in k or k in program.inputs}
    return dict(**extra,format='rootbit-abi-1', program=program.name, accounts=accounts,
                inputs=layout(program.inputs), instructionBytes=program.input_size,
                pdas=[dict(account=k,seeds=[ast.unparse(x) for x in seeds])
                      for _,k,seeds in program.pdas])

def sdk(abi):
    return 'export const abi = '+json.dumps(abi,indent=2)+';\n'+r"""
export function errorName(code) {
  return Object.entries(abi.errors ?? {}).find(([,value])=>value===code)?.[0];
}
function get(obj,name) {
  if (!Object.hasOwn(obj,name)) throw new TypeError('Missing '+name);
  return obj[name];
}
export function encode(args) {
  const bytes = new Uint8Array(abi.instructionBytes);
  const view = new DataView(bytes.buffer);
  for (const {name,offset,type} of abi.inputs) {
    const v = get(args,name);
    if (type === 'pubkey') {
      const key = v?.toBytes?.() ?? v;
      if (!(key instanceof Uint8Array) || key.length !== 32) throw new TypeError(name);
      bytes.set(key,offset);
    } else {
      if (typeof v !== 'bigint' && !Number.isSafeInteger(v)) throw new TypeError(name);
      const n = BigInt(v);
      if (n<0n || n>(type==='u8' ? 255n : 0xffffffffffffffffn)) throw new RangeError(name);
      const range=abi.ranges?.[abi.rangeFields?.[name]];
      if(range && (n<BigInt(range.min)||n>BigInt(range.max))) throw new RangeError(abi.rangeFields[name]);
      const kind=abi.enumFields?.[name];
      if(kind && n>=BigInt(abi.enums[kind].length)) throw new RangeError(kind);
      if (type==='u8') view.setUint8(offset,Number(n));
      else view.setBigUint64(offset,n,true);
    }
  }
  return bytes;
}
// Provide the @solana/web3.js v1 namespace. Supply already derived PDA keys.
export function instruction(web3, programId, accounts, args) {
  const keys = abi.accounts.map(a => ({
    pubkey:new web3.PublicKey(a.address ?? get(accounts,a.name)),
    isSigner:a.signer, isWritable:a.writable
  }));
  if(new Set(keys.map(m=>m.pubkey.toBase58())).size!==keys.length) throw Error('Duplicate account');
  return new web3.TransactionInstruction({
    programId:new web3.PublicKey(programId), keys, data:Buffer.from(encode(args))
  });
}
"""

def typed(abi,rust=False):
    """Generate dependency-free typed wire encoders with ordered account metadata."""
    fields=abi['inputs']
    suffix=abi.get('borsh')
    if suffix and rust:
        raise UnsupportedClient("Borsh bundles currently generate TypeScript clients")
    acc=abi['accounts']
    if rust:
        from .language import address
        out=['pub type Key=[u8;32];','#[allow(non_snake_case)]\npub struct Args {']
        for f in fields:
            out.append('pub arg_'+f['name']+': '+('Key' if f['type']=='pubkey' else f['type'])+',')
        out+=['}','pub fn encode(args:&Args)->Vec<u8>{','let mut data=Vec::new();']
        for f in fields:
            arg='args.arg_'+f['name']
            out.append('data.extend_from_slice(&'+arg+('' if f['type']=='pubkey' else '.to_le_bytes()')+');')
        out+=['data','}','#[allow(non_snake_case)]\npub struct Accounts {']
        for a in acc:
            if not a['address']:out.append('pub key_'+a['name']+': Key,')
        out+=['}','pub struct Meta { pub key:Key,pub signer:bool,pub writable:bool }',
              'pub fn metas(keys:&Accounts)->Vec<Meta>{vec![']
        for a in acc:
            key=str(list(address(a['address']))) if a['address'] else 'keys.key_'+a['name']
            out.append('Meta{key:'+key+', signer:'+str(a['signer']).lower()+', writable:'+str(a['writable']).lower()+'},')
        out+=[']}',
            "pub fn checked_metas(keys:&Accounts)->Result<Vec<Meta>, &'static str>{",
            'let values=metas(keys);',
            'for (i,m) in values.iter().enumerate(){ if values[..i].iter().any(|x| x.key==m.key){return Err("Duplicate account");} }',
            'Ok(values)}']
        out.append("pub fn checked_encode(args:&Args)->Result<Vec<u8>, &'static str>{")
        for f in fields:
            domain=abi.get('rangeFields',{}).get(f['name'])
            if domain:
                bounds=abi['ranges'][domain]
                out.append(f'if !({bounds["min"]}..={bounds["max"]}).contains(&args.arg_{f["name"]}) {{return Err("{domain}");}}')
            kind=abi.get('enumFields',{}).get(f['name'])
            if kind and len(abi['enums'][kind])<256:
                limit=len(abi['enums'][kind])
                out.append(f'if args.arg_{f["name"]} >= {limit} {{return Err("{kind}");}}')
        out+=['Ok(encode(args))}']
        for name,code in abi.get('errors',{}).items():
            out.append(f'#[allow(non_upper_case_globals)]\npub const ERROR_{name}: u32 = {code};')
    else:
        out=[]
        for key in ('errors','enums','arrays'):
            if key in abi:out.append('export const '+key+' = '+json.dumps(abi[key])+' as const;')
        if abi.get('errors'):
            out.append("export function errorName(code:number){return Object.entries(errors).find(([,v])=>v===code)?.[0];}")
        if suffix:
            from .borsh import typescript
            out.append(typescript(suffix))
        out.append('export type Args = {')
        if suffix:
            for f in suffix['fields']:
                kind = 'string' if f['kind'] == 'string' else 'readonly string[]'
                out.append(json.dumps(f['name'])+': '+kind+';')
        for f in fields:
            out.append(json.dumps(f['name'])+': '+dict(u8='number',u64='bigint',pubkey='Uint8Array')[f['type']]+';')
        alloc = ('const suffix=writeSuffix(args);const data=new Uint8Array('
                 +str(abi['fixedInstructionBytes'])+'+suffix.length);data.set(suffix,'
                 +str(abi['fixedInstructionBytes'])+');' if suffix else
                 'const data=new Uint8Array('+str(abi['instructionBytes'])+');')
        out+=['};','export type Accounts = {'+''.join(json.dumps(a['name'])+':string;' for a in acc if not a['address'])+'};',
              'export function encode(args:Args){'+alloc+'const view=new DataView(data.buffer);']
        for f in fields:
            val='args['+json.dumps(f['name'])+']'
            pos=str(f['offset'])
            out.append('{const x='+val+';')
            if f['type']=='pubkey':out.append('if(!(x instanceof Uint8Array)||x.length!==32)throw RangeError("pubkey");data.set(x,'+pos+');')
            elif f['type']=='u8':out.append('if(!Number.isInteger(x)||x<0||x>255)throw RangeError("u8");view.setUint8('+pos+',x);')
            else:out.append('if(typeof x!=="bigint"||x<0n||x>0xffffffffffffffffn)throw RangeError("u64");view.setBigUint64('+pos+',x,true);')
            domain=abi.get('rangeFields',{}).get(f['name'])
            if domain:
                bounds=abi['ranges'][domain]
                out.append(f'if(BigInt(x)<{bounds["min"]}n||BigInt(x)>{bounds["max"]}n)throw RangeError("{domain}");')
            kind=abi.get('enumFields',{}).get(f['name'])
            if kind:out.append(f'if(x>={len(abi["enums"][kind])})throw RangeError("{kind}");')
            out.append('}')
        if 'linkedSelector' in abi:
            out.append('if(data[0]!=='+json.dumps(abi['linkedSelector'])+')throw RangeError("selector");')
        out+=['return data;}','export function instruction(programId:string, accounts:Accounts,args:Args){'+
              ('const keys=[' if len(acc)>1 else 'return {programId,data:encode(args),keys:[')]
        for a in acc:
            key=json.dumps(a['address']) if a['address'] else 'accounts['+json.dumps(a['name'])+']'
            out.append('{pubkey:'+key+',isSigner:'+json.dumps(a['signer'])+',isWritable:'+json.dumps(a['writable'])+'},')
        if len(acc)>1:
            out+=[''' ]; if(new Set(keys.map(m=>m.pubkey)).size!==keys.length)throw Error("Duplicate account");
return {programId,data:encode(args),keys};}''']
        else:
            out+=[']};}']
        out.extend(decoders(abi))
    return '\n'.join(out)+'\n'


def decoders(abi):
    """Generate strict readers for fixed-size instruction and account layouts."""
    out=['export const idl = '+json.dumps(abi,indent=2)+' as const;']
    def reader(name,size,fields):
        out.append(f'export function {name}(data:Uint8Array) {{')
        dynamic = name == 'decodeInstruction' and 'borsh' in abi
        op = '<' if dynamic else '!=='
        out.append(f'if(data.byteLength{op}{size}) throw RangeError("{name} length");')
        if name == 'decodeInstruction' and 'linkedSelector' in abi:
            out.append('if(data[0]!=='+json.dumps(abi['linkedSelector'])+')throw RangeError("selector");')
        out.append('const v=new DataView(data.buffer,data.byteOffset,data.byteLength);')
        out.append('return {')
        for field in fields:
            pos=field['offset']
            kind=field['type']
            if kind.startswith('opaque'):
                end=pos+int(kind[6:])
                if not 0 <= pos < end <= size:
                    raise ValueError("opaque field outside fixed layout")
                value=f'Uint8Array.from(data.subarray({pos},{end}))'
            else:
                value={'u32':f'v.getUint32({pos},true)','u8':f'v.getUint8({pos})','u64':f'v.getBigUint64({pos},true)',
                       'pubkey':f'Uint8Array.from(data.subarray({pos},{pos+32}))'}[kind]
            out.append('['+json.dumps(field['name'])+']: '+value+',')
        if dynamic:
            out.append(f'...readSuffix(data.subarray({size})),')
        out.append('};}')
    reader('decodeInstruction',abi.get('fixedInstructionBytes',abi.get('instructionBytes')),abi['inputs'])
    for account in abi['accounts']:
        if account['size'] is not None and account['fields']:
            reader('decode_'+account['name'],account['size'],account['fields'])
    return out
