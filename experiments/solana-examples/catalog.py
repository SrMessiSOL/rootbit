from pathlib import Path
import re,json,tomllib,subprocess,os
base=Path(os.environ.get('SOLANA_EXAMPLES',str(Path(__file__).resolve().parents[3]/'sf-examples'))).resolve()
revision='dbda10716155e8a00ca2023d8660c32035bf17c4'
if subprocess.check_output(['git','-c','safe.directory='+base.as_posix(),'-C',str(base),'rev-parse','HEAD'],text=True).strip()!=revision:
 raise ValueError('Wrong Solana examples revision')
topics=[]
for section in (base/'README.md').read_text(encoding='utf8').split('## The example programs')[1].split('\n## ')[1:]:
 for block in section.split('\n### ')[1:]:
  links={k:p.split('/program/src/')[0] for k,p in re.findall(r'\[(anchor|native|pinocchio)\]\(\./([^#)]+)',block)}
  assert links
  topics.append(dict(group=section.splitlines()[0],topic=block.splitlines()[0],references=links))
projects={}
for topic in topics:
 for k,p in topic['references'].items():
  if p in projects: continue
  projects[p]=[]
  for m in sorted((base/p).rglob('Cargo.toml')):
   if 'target' in m.parts:continue
   data=tomllib.loads(m.read_text(encoding='utf8'))
   lib=data.get('lib',{})
   if 'cdylib' in lib.get('crate-type',[]):
    projects[p].append(dict(manifest=m.relative_to(base).as_posix(),elf=lib.get('name',data['package']['name']).replace('-','_')+'.so'))
# The index omits some crates. Discover them from tracked manifest files.
linked=set(projects)
known={item['manifest'] for group in projects.values() for item in group}
for item in subprocess.check_output(['git','-c','safe.directory='+base.as_posix(),'-C',str(base),'ls-files','*/Cargo.toml'],text=True).splitlines():
 if item in known:continue
 data=tomllib.loads((base/item).read_text(encoding='utf8'))
 lib=data.get('lib',{})
 if 'cdylib' not in lib.get('crate-type',[]):continue
 parts=item.split('/')
 index=next(i for i,x in enumerate(parts) if x in ('anchor','native','pinocchio'))
 folder='/'.join(parts[:index+1])
 projects.setdefault(folder,[]).append(dict(manifest=item,elf=lib.get('name',data['package']['name']).replace('-','_')+'.so'))
if __name__=='__main__':
 assert len(topics)==55 and len(linked)==73 and len(projects)==76 and all(projects.values())
 print(len(topics),len(projects),[p for p,v in projects.items() if not v])
 Path('catalog.json').write_text(json.dumps(dict(revision=revision,unlisted=sorted(set(projects)-linked),topics=topics,projects=projects),indent=2))
