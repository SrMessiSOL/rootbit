"""Rebuild unmodified and validation-matched peers in isolated scratch workspaces."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
PIN = 'dbda10716155e8a00ca2023d8660c32035bf17c4'
TARGET = 'sbpfv3-solana-solana'
FLAGS = '-Zremap-cwd-prefix='
PROJECTS = {
    'unblock': ('tokens/token-2022/transfer-hook/block-list/pinocchio/program', 'block_list',
                '8fcc9e150c7526a3d96b4615da97f1ce8dedeb9a0fd921a43b357007e11e0701'),
    'rates': ('security/rate-limit/pinocchio/program', 'rate_limit_pinocchio_program',
              '6b02ebbe2d2f0530bd7ef6d82b9a472cfc9dfdb0789c06631a40663d8223e071'),
}


def digest(raw):
    return sha256(raw).hexdigest()


def write(path, body):
    path.write_text(body, encoding='utf8', newline='\n')


def swap(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Unexpected upstream text: ' + old)
    return text.replace(old, new)


def change(src, kind):
    lib = src / 'lib.rs'
    text = lib.read_text(encoding='utf8')
    text = swap(text, '#![no_std]', '#![no_std]\nmod parity;')
    if kind == 'unblock':
        # All other selectors keep their original implementation.
        text = swap(text, 'UnblockWallet::try_from(&*accounts)?.process()',
                    'parity::unblock(_program_id, accounts, remaining_data)')
        text = swap(text, 'return Err(BlockListError::InvalidInstruction.into());',
                    'return Err(ProgramError::InvalidInstructionData);')
    else:
        withdraw = src / 'instructions' / 'withdraw.rs'
        body = withdraw.read_text(encoding='utf8')
        body = swap(body, 'error::RateLimitError, ', '')
        body = swap(body, '    sysvars::{clock::Clock, Sysvar},\n', '')
        start = body.index('    let [admin, vault_account')
        end = body.index('    let seeds = [',start)
        body = body[:start] + """    let [admin, vault_account, vault_token_account, destination_token_account, spl] = accounts else {
        return Err(ProgramError::NotEnoughAccountKeys);
    };
    let (id_bytes, bump_bytes) = crate::parity::charge(
        program_id, admin, vault_account, vault_token_account, destination_token_account, spl, amount,
    )?;

""" + body[end:]
        write(withdraw, body)
        vault = src / 'state' / 'vault.rs'
        body = vault.read_text(encoding='utf8')
        body = swap(body, 'AccountView, Address, ProgramResult', 'AccountView, ProgramResult')
        # Split the peer's loader to enforce the common first-error order.
        # Keep its checked length, original zero-copy cast and typed fields.
        start = body.index('    /// Validates owner, length, discriminator')
        end = body.index('        RefMut::try_map',start)
        body = body[:start] + """    pub(crate) fn layout_mut(account: &mut AccountView) -> Result<RefMut<'_, Self>, ProgramError> {
""" + body[end:]
        start = body.index('    pub(crate) fn layout_mut')
        end = body.index('    pub fn init(',start)
        chunk = body[start:end].replace('ProgramError::InvalidAccountData', 'ProgramError::Custom(6)')
        chunk = chunk[:chunk.index('            if vault.discriminator')] + chunk[chunk.index('            Ok(vault)'):]
        body = body[:start] + chunk + """    pub(crate) fn check_header(&self) -> ProgramResult {
        if self.discriminator != Self::DISCRIMINATOR || self.version != Self::VERSION {
            return Err(ProgramError::InvalidAccountData);
        }
        Ok(())
    }

""" + body[end:]
        start = body.index('    /// Refills every bucket')
        end = body.index('            if *cost > bucket.available()',start)
        body = body[:start] + """    pub(crate) fn costs(&self, amount: u64) -> Result<[u64; BUCKET_COUNT], ProgramError> {
        let mut costs = [0u64; BUCKET_COUNT];
        for (cost, bucket) in costs.iter_mut().zip(self.buckets.iter()) {
            *cost = bucket.cost(amount).map_err(|_| ProgramError::Custom(13))?;
        }
        Ok(costs)
    }

    pub(crate) fn consume(&mut self, now: i64, costs: [u64; BUCKET_COUNT]) -> ProgramResult {
        self.refill_all(now)?;
        for (cost, bucket) in costs.iter().zip(self.buckets.iter()) {
""" + body[end:]
        write(vault,body)
    write(lib,text)
    module = 'block.rs' if kind == 'unblock' else 'rates.rs'
    shared = (HERE / 'common.rs').read_text(encoding='utf8')
    write(src / 'parity.rs', shared + '\n' + (HERE / module).read_text(encoding='utf8'))


def export(source, kind, root):
    path, _, _ = PROJECTS[kind]
    archive = subprocess.check_output(['git', 'archive', '--format=zip', PIN,
                                       'Cargo.toml', 'Cargo.lock', path + '/Cargo.toml', path + '/src'], cwd=source)
    with ZipFile(BytesIO(archive)) as files:
        for filename in files.namelist():
            if filename.startswith(path + '/src/') and filename.endswith('.rs'):
                dest = root / 'program' / filename[len(path) + 1:]
                dest.parent.mkdir(parents=True, exist_ok=True)
                write(dest, files.read(filename).decode().replace('\r\n', '\n'))
        lock = files.read('Cargo.lock')
        (root / 'Cargo.lock').write_bytes(lock)
        deps = files.read('Cargo.toml').decode().split('[workspace.dependencies]')[1]
        program = files.read(path + '/Cargo.toml').decode().split('[dev-dependencies]')[0]
    # Keep the library types and upstream overflow policy. Tests are not linked.
    profile = '[profile.release]\noverflow-checks = true\n' if kind == 'rates' else ''
    write(root / 'Cargo.toml', '[workspace]\nmembers=["program"]\nresolver="2"\n'
          + profile + '[workspace.dependencies]' + deps)
    write(root / 'program' / 'Cargo.toml', program)
    return digest(lock)


def fingerprint(root):
    names = ['Cargo.toml', 'Cargo.lock', 'program/Cargo.toml']
    names += sorted(p.relative_to(root).as_posix() for p in (root / 'program/src').rglob('*.rs'))
    hashes = {n: digest((root / n).read_bytes()) for n in names}
    return digest(json.dumps(hashes, sort_keys=True, separators=(',', ':')).encode())


def build(source, tools, out):
    suffix = '.exe' if os.name == 'nt' else ''
    rust = tools / 'rust/bin'
    llvm = tools / 'llvm/bin'
    rustc, cargo, strip = rust/('rustc'+suffix), rust/('cargo'+suffix), llvm/('llvm-objcopy'+suffix)
    versions = [subprocess.check_output([tool, '--version'], text=True).splitlines()[0]
                for tool in (rustc, cargo, strip)]
    if '96d65bc22' not in versions[0] or 'bbbd3a760' not in versions[1]:
        raise ValueError('Use platform-tools v1.59')
    out.mkdir(exist_ok=True, parents=True)
    options = ['build', '--locked', '--offline', '--target', TARGET, '--release', '-j', '2']
    catalog = dict(upstream=PIN, tools=versions, target=TARGET, cargo=options, rustflags=FLAGS,
                   objcopy=['--strip-all'], builds={'original': {}, 'matched': {}})
    with TemporaryDirectory(dir=out) as folder:
        env = dict(os.environ, RUSTC=str(rustc), RUSTFLAGS=FLAGS, CARGO_NET_OFFLINE='true',
                   PATH=os.pathsep.join([str(rust), str(llvm), os.environ['PATH']]))
        env.pop('CARGO_ENCODED_RUSTFLAGS', None)
        target = Path(env.get('CARGO_TARGET_DIR', Path(folder)/'target')).resolve()
        env['CARGO_TARGET_DIR'] = str(target)
        for kind, (path, name, lock) in PROJECTS.items():
            project = Path(folder) / name
            upstream_lock = export(source, kind, project)
            # Prune unrelated workspace packages without fetching or updating.
            subprocess.run([cargo, 'tree', '--offline', '--target', TARGET], env=env, cwd=project,
                           stdout=subprocess.DEVNULL, check=True)
            if digest((project/'Cargo.lock').read_bytes()) != lock:
                raise ValueError('Dependency drift for ' + kind)
            for variant, builds in catalog['builds'].items():
                if variant == 'matched':
                    change(project/'program/src', kind)
                sources = fingerprint(project)
                subprocess.run([cargo, *options], cwd=project, env=env, check=True)
                rel = variant + '/' + name + '.so'
                image = out/rel
                image.parent.mkdir(exist_ok=True)
                subprocess.run([strip, '--strip-all', target/TARGET/'release'/image.name, image], check=True)
                builds[kind] = dict(path=rel, program=path, source_sha256=sources,
                                    upstream_lock_sha256=upstream_lock, lock_sha256=lock,
                                    elf_bytes=image.stat().st_size, elf_sha256=digest(image.read_bytes()))
                print(variant, kind, builds[kind]['elf_sha256'], flush=True)
    write(out/'manifest.json', json.dumps(catalog, sort_keys=True, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('source', 'tools', 'out'):
        parser.add_argument('--'+flag, required=True, type=Path)
    args = parser.parse_args()
    build(args.source.resolve(), args.tools.resolve(), args.out.resolve())
