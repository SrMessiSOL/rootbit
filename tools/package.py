"""Offline, reproducible zipapp and VS Code packages. Run from the repository root."""
import json
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
from pathlib import Path
import xml.etree.ElementTree as ET

version = json.loads(Path("editor/package.json").read_bytes())["version"]
dist=Path('dist')
dist.mkdir(exist_ok=True)
def put(z,name,data):
    item=ZipInfo(Path(name).as_posix())
    item.create_system=3
    item.external_attr=0o100644<<16
    z.writestr(item,data,compress_type=ZIP_DEFLATED)
app=dist/'rootbit'
app.write_bytes(b'#!/usr/bin/env python3\n')
with ZipFile(app,'a') as z:
    put(z,'rb/play.html',Path('rb/play.html').read_bytes())
    for p in [Path('rootbit.py'),*sorted(Path('rb').glob('*.py')), *sorted(Path('rb/checks').glob('*.py'))]:
        put(z,str(p),p.read_bytes())
    for p in sorted(Path('rb/stdlib').glob('*')):put(z,str(p),p.read_bytes())
    for p in sorted(Path('rb/templates').glob('*.root')):put(z,str(p),p.read_bytes())
    put(z,'__main__.py','from rootbit import main\nmain()\n')
app.chmod(0o755)
manifest=f'''<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata><Identity Language="en-US" Id="rootbit-language" Version="{version}" Publisher="rootbit-local"/>
<DisplayName>Rootbit Language</DisplayName><Description xml:space="preserve">Rootbit syntax and diagnostics</Description>
<Categories>Programming Languages</Categories><Properties><Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.85.0"/></Properties></Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
<Dependencies/><Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets>
</PackageManifest>'''
types='''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="json" ContentType="application/json"/><Default Extension="js" ContentType="application/javascript"/><Default Extension="md" ContentType="text/markdown"/><Default Extension="vsixmanifest" ContentType="text/xml"/>
</Types>'''
with ZipFile(dist/f'rootbit-{version}.vsix','w') as z:
    for k,v in [('extension.vsixmanifest',manifest),('[Content_Types].xml',types)]:
        ET.fromstring(v)
        put(z,k,v)
    for f in ('package.json','extension.js','README.md','rootbit.tmLanguage.json'):
        p=Path('editor')/f
        if f.endswith('.json'):json.loads(p.read_bytes())
        put(z,'extension/'+f,p.read_bytes())
