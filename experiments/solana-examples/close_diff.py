"""Compare compiler branch and base revision using local, ephemeral VM accounts."""
import subprocess,types,json
from pathlib import Path
from rb.compiler import compile_program
from rb.ir import encode
from solders.account import Account
from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solders.litesvm import LiteSVM
from solders.instruction import Instruction,AccountMeta as M
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
ref=types.ModuleType("rb.baseline")
ref.__package__='rb'
repo=Path(__file__).resolve().parents[2]
exec(subprocess.check_output(['git','-c','safe.directory='+repo.as_posix(),'-C',str(repo),'show','49716e2324cba6de6d7d4d36b0e456d018923550:rb/compiler.py']),ref.__dict__)
def test(image,pda,case):
 vm=LiteSVM()
 pid=Pubkey.from_bytes(bytes([22])*32)
 fee,owner,signer=[Keypair.from_seed(bytes([j])*32) for j in (5,6,7)]
 vm.add_program(pid,image)
 vm.airdrop(fee.pubkey(),1000000000)
 dst=owner.pubkey()
 src=Pubkey.find_program_address([b'order',bytes(dst)],pid)[0] if pda else signer.pubkey()
 payload=(bytes(dst)+bytes(7)) if pda else (bytes([1])+bytes(14))
 vm.set_account(src,Account(3000000,payload,pid))
 vm.set_account(dst,Account(2000000,b'',Pubkey.default()))
 ix=Instruction(pid,bytes([case]),[M(src,not pda,True),M(dst,bool(pda),True)])
 res=vm.send_transaction(Transaction.new_signed_with_payer([ix],fee.pubkey(),[fee,owner if pda else signer],vm.latest_blockhash()))
 fail=isinstance(res,FailedTransactionMetadata)
 assert fail==bool(case)
 assert vm.get_balance(dst)==(2000000 if fail else 5000000)
 assert vm.get_account(src)==(Account(3000000,payload,pid) if fail else None)
 return (str(res.err()) if fail else None,(res.meta() if fail else res).compute_units_consumed())
rows=[]
for pda,src in enumerate(["""program redeem
checked integers
input tag:u8
account ticket signer mut owned kind:u8 value:u64 zone:u32 seat:u16
account refund mut
require tag == 0
require ticket.kind == 1
close(ticket, refund)
accept""","""program cancel
checked integers
input tag:u8
account order mut owned authority:pubkey count:u32 limit:u16 status:u8
account user signer mut
pda order = ["order", user.key]
require tag == 0
require order.authority == user.key
close_pda(order, user)
accept"""]):
 old,new=[c(encode(src))[0] for c in (ref.compile_program,compile_program)]
 for case in [0,1]:
  a,b=[test(im,pda,case) for im in (old,new)]
  assert a[0]==b[0] and a[1]>=b[1] and len(new)<len(old)
  rows.append([pda,case,len(old),len(new),a[1],b[1]])
print(rows)
Path('close-results.json').write_text(json.dumps(rows))
