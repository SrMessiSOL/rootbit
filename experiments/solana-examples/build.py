from catalog import *
import shutil,sys,hashlib
from collections import Counter
outputs=Counter(item["elf"] for items in projects.values() for item in items)
tools=Path(os.environ['PLATFORM_TOOLS']).resolve()
env=dict(os.environ,RUSTC=str(tools/'rust/bin/rustc.exe'),RUSTFLAGS='-Zremap-cwd-prefix=',PATH=os.pathsep.join([str(tools/'llvm/bin'),str(tools/'rust/bin'),os.environ['PATH']]))
target='sbpfv3-solana-solana'
failures=[]
if not sys.argv[1:]:sys.exit('Supply at least one catalog project prefix')
for snapshot in Path('.').glob('*.Cargo.lock'):
 name=snapshot.name.split('.')[0]
 domain='tokens' if name.startswith('token-') else 'basics'
 folder=name[6:] if domain=='tokens' else {'checking':'checking-accounts','lifecycle':'account-lifecycle','cpi-native':'cross-program-invocation'}.get(name,name)
 if name.startswith('token-2022-'):
  folder='token-2022/'+name.removeprefix('token-2022-').replace('__','/')
 flavor='native' if name=='cpi-native' else 'pinocchio' if folder=='token-2022/transfer-hook/block-list' else 'anchor'
 if name.startswith('workspace-'):
  domain,folder,flavor=name.removeprefix('workspace-').split('__')
  if '/'.join((domain,folder,flavor)) not in projects:sys.exit('Unknown workspace lock '+name)
 if not any((domain+'/'+folder+'/'+flavor).startswith(prefix) for prefix in sys.argv[1:]):continue
 lock=base/domain/folder/flavor/'Cargo.lock'
 if lock.exists() and lock.read_text()!=snapshot.read_text():sys.exit('Unexpected local lock file '+str(lock))
 if not lock.exists():lock.write_bytes(snapshot.read_bytes())
for p,items in projects.items():
 if not any(p.startswith(prefix) for prefix in sys.argv[1:]):continue
 for item in items:
  dest=Path('artifacts',p).resolve()
  dest.mkdir(parents=True,exist_ok=True)
  out=dest/item['elf']
  if out.exists():out.unlink()
  cmd=[tools/'rust/bin/cargo.exe','build','--manifest-path',item['manifest'],'--target',target,'--locked','--release','-j','4','--message-format=json']
  # Independent workspaces can share crate name, version and output filename.
  # Vary only the final crate's metadata, leaving dependency caches shared.
  if outputs[item['elf']]>1:
   cmd[1]='rustc'
   cmd.extend(['--lib','--','-Cmetadata='+hashlib.sha256(item['manifest'].encode()).hexdigest()[:16]])
  print(p,flush=True)
  with (dest/'compile.log').open('w') as log:
   proc=subprocess.run(cmd,env=env,cwd=base,stdout=subprocess.PIPE,stderr=log,text=True,encoding='utf8')
   found=[]
   for line in proc.stdout.splitlines():
    obj=json.loads(line)
    if obj.get('reason')=='compiler-message':print(obj['message']['rendered'],file=log)
    found.extend(x for x in obj.get('filenames',[]) if Path(x).name==item['elf'])
   if proc.returncode or not found:
    failures.append(p)
    continue
   subprocess.run([tools/'llvm/bin/llvm-objcopy.exe','--strip-all',found[-1],out],check=True)
print('Failed',failures)
sys.exit(bool(failures))
