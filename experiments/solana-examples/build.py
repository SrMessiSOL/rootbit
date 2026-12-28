from catalog import *
import shutil,sys
tools=Path(os.environ['PLATFORM_TOOLS']).resolve()
env=dict(os.environ,RUSTC=str(tools/'rust/bin/rustc.exe'),RUSTFLAGS='-Zremap-cwd-prefix=',PATH=os.pathsep.join([str(tools/'llvm/bin'),str(tools/'rust/bin'),os.environ['PATH']]))
target='sbpfv3-solana-solana'
failures=[]
if not sys.argv[1:]:sys.exit('Supply at least one catalog project prefix')
for snapshot in Path('.').glob('*.Cargo.lock'):
 name=snapshot.name.split('.')[0]
 domain='tokens' if name.startswith('token-') else 'basics'
 folder=name[6:] if domain=='tokens' else {'checking':'checking-accounts','lifecycle':'account-lifecycle','cpi-native':'cross-program-invocation'}.get(name,name)
 flavor='native' if name=='cpi-native' else 'anchor'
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
