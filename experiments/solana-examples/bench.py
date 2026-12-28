from solders.litesvm import LiteSVM
from solders.account import Account
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.instruction import Instruction, AccountMeta as M
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from rb.compiler import compile_program
from rb.ir import encode
from transfer import transfer,lifecycle
from catalog import projects,Path,json
from hashlib import sha256
def u(n):return n.to_bytes(8,'little')
def disc(s):return sha256(s.encode()).digest()[:8]
def run(op,kind,image,case):
 anchor=kind=='anchor'
 counter=op=='counter'
 direct=op=='direct'
 vm=LiteSVM()
 pid=Pubkey.from_string('BmDHboaj1kBUoinJKKSRqKfMeRKJqQqEbUj1VgzeQe4A' if counter else '4fQVnLWKKKYxtxgGn7Haw8v2g2Hzbu8K61JvWKvqAi7W')
 vm.add_program(pid,image)
 fee,payer,dest=[Keypair.from_seed(bytes([i])*32) for i in (1,2,3)]
 vm.airdrop(fee.pubkey(),1000000000)
 a,b=payer.pubkey(),dest.pubkey()
 owner=pid if direct or counter else Pubkey.default()
 prefix=disc('account:Counter') if anchor and counter else b''
 initial=prefix+u(41) if counter else b''
 vm.set_account(a,Account(10000000,initial,owner))
 vm.set_account(b,Account(2000000,b'',Pubkey.default()))
 sign=not counter and case!='unsigned'
 accounts=[M(a,sign,case!='readonly')]
 if not counter:
  accounts.append(M(b,False,True))
  if not direct:accounts.append(M(Pubkey.default(),False,False))
 name={'counter':'increment','direct':'transfer_sol_with_program','cpi':'transfer_sol_with_cpi'}[op]
 data=disc('global:'+name) if anchor else bytes([int(direct)])
 amount=10000001 if case=='insufficient' else 12345
 if not counter:data+=u(amount)
 tx=Transaction.new_signed_with_payer([Instruction(pid,data,accounts)],fee.pubkey(),[fee,payer] if sign else [fee],vm.latest_blockhash())
 res=vm.send_transaction(tx)
 fail=isinstance(res,FailedTransactionMetadata)
 meta=res.meta() if fail else res
 x,y=vm.get_account(a),vm.get_account(b)
 delta=0 if fail or counter else amount
 expected=prefix+u(42) if counter and not fail else initial
 ok=(fail==(case!='success') and (x.lamports,y.lamports,x.data,y.data,x.owner,y.owner)==(10000000-delta,2000000+delta,expected,b'',owner,Pubkey.default()))
 return dict(operation=op,framework=kind,case=case,bytes=len(image),cu=meta.compute_units_consumed(),match=ok,error=str(res.err()) if fail else None,logs=meta.logs(),sha256=sha256(image).hexdigest())
def check(kind,image,case):
 vm=LiteSVM()
 pid=Pubkey.from_string('ECWPhR3rJbaPfyNFgphnjxSEexbTArc7vxD8fnW6tgKw')
 vm.add_program(pid,image)
 fee,payer,fresh,existing=[Keypair.from_seed(bytes([i])*32) for i in (1,2,3,4)]
 vm.airdrop(fee.pubkey(),1000000000)
 a,b,c=payer.pubkey(),fresh.pubkey(),existing.pubkey()
 vm.set_account(a,Account(2000000,b'',Pubkey.default()))
 if case=='funded':vm.set_account(b,Account(2000000,b'',Pubkey.default()))
 vm.set_account(c,Account(2000000,b'',Pubkey.default() if case=='owner' else pid))
 before=[vm.get_account(k) for k in (a,b,c)]
 sign=case!='unsigned'
 accounts=[M(a,sign,False),M(b,False,True),M(c,False,True),M(Pubkey.default(),False,False)]
 data=disc('global:check_accounts') if kind=='anchor' else b''
 tx=Transaction.new_signed_with_payer([Instruction(pid,data,accounts)],fee.pubkey(),[fee,payer] if sign else [fee],vm.latest_blockhash())
 res=vm.send_transaction(tx)
 fail=isinstance(res,FailedTransactionMetadata)
 meta=res.meta() if fail else res
 expected=case=='success' or (case=='unsigned' and kind=='native') or (case=='funded' and kind=='anchor')
 ok=(not fail)==expected and before==[vm.get_account(k) for k in (a,b,c)]
 return dict(operation='checking',framework=kind,case=case,bytes=len(image),cu=meta.compute_units_consumed(),match=ok,error=str(res.err()) if fail else None,logs=meta.logs(),sha256=sha256(image).hexdigest())
def profile(op,kind,image,case):
 vm=LiteSVM()
 pid=Pubkey.from_string('BHBPyVoMppXAFcJDiuZ4Pr7J6fq4Si6ihAJ1omvFkd6Q')
 vm.add_program(pid,image)
 fee,user=[Keypair.from_seed(bytes([j])*32) for j in [8,9]]
 vm.airdrop(fee.pubkey(),1000000000)
 dst=user.pubkey()
 src=Pubkey.find_program_address([b'profile',bytes(dst)],pid)[0]
 if case=='wrong_pda':src=Pubkey.from_bytes(bytes([25])*32)
 sign=case!='unsigned'
 a,b=M(src,False,True),M(dst,sign,True)
 accounts=[a,b,M(Pubkey.default(),False,False)]
 payload=bytes(49)
 if op=='update':
  payload=bytes(49)+bytes(range(12)) if case=='extended' else bytes(50 if case=='invalid_size' else 49)
 data=bytes([4])
 if kind=='native':
  data=bytes([3])
  payload=bytes(14)
 if kind=='anchor':
  accounts=[b,a]
  data=disc('global:close')
  payload=disc('account:Profile')+bytes(dst)+bytes(17)
 vm.set_account(src,Account(3000000,payload,pid))
 vm.set_account(dst,Account(2000000,b'',Pubkey.default()))
 if op=='update':data=bytes([1])+bytes(range(1,50))
 before=vm.get_account(src)
 tx=Transaction.new_signed_with_payer([Instruction(pid,data,accounts)],fee.pubkey(),[fee,user] if sign else [fee],vm.latest_blockhash())
 res=vm.send_transaction(tx)
 fail=isinstance(res,FailedTransactionMetadata)
 meta=res.meta() if fail else res
 if op=='update':
  expected=before if fail else Account(3000000,data[1:]+payload[49:],pid)
  ok=(fail==(case not in ('success','extended')) and vm.get_account(src)==expected and vm.get_balance(dst)==2000000)
 else:ok=fail==(case!='success') and vm.get_account(src)==(before if fail else None) and vm.get_balance(dst)==(2000000 if fail else 5000000)
 return dict(operation=op,framework=kind,case=case,bytes=len(image),cu=meta.compute_units_consumed(),match=ok,error=str(res.err()) if fail else None,logs=meta.logs(),sha256=sha256(image).hexdigest())

rows=[]
for op in ['counter','cpi','direct','checking','close','update']:
 group='basics/'+('counter' if op=='counter' else 'transfer-sol')
 if op in ('close','update'): group='basics/account-lifecycle'
 if op=='checking': group='basics/checking-accounts'
 for kind in ['rootbit','anchor','pinocchio','native']:
  if op=='update' and kind not in ('rootbit','pinocchio'):continue
  if kind=='rootbit':
   if op in ('cpi','direct'):image=transfer()
   elif op in ('close','update'):image=lifecycle()
   else:image=compile_program(encode(Path(op+'.root').read_text()),compact_math=True,register_alloc=True,typed_ranges=True)[0]
  else:
   p=group+'/'+kind
   if not projects.get(p):continue
   f=Path('artifacts',p,projects[p][0]['elf'])
   if not f.exists():continue
   image=f.read_bytes()
  for case in ['success','extended','invalid_size','wrong_pda','unsigned'] if op=='update' else ['success','wrong_pda','unsigned'] if op=='close' else ['success','owner','unsigned','funded'] if op=='checking' else ['success','readonly']+([] if op=='counter' else ['unsigned','insufficient']):
   r=profile(op,kind,image,case) if op in ('update','close') else check(kind,image,case) if op=='checking' else run(op,kind,image,case)
   rows.append(r)
   if case=='success' or not r['match']:print(op,kind,case,len(image),r['cu'],r['match'],r['error'])
Path('results.json').write_text(json.dumps(rows,indent=2))
assert all(r['match'] for r in rows)
