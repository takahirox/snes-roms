"""Stage pinned, ROM-free browser runtime files for the Novel Editor."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PREVIEW = ROOT / 'tools/yonaki/preview'
CACHE = ROOT / 'build/preview-runtime'
SNES_RUST = '38ef45d487aac56ccdf4c581360d3cda2aca5931'
SDK = '34'
SDK_HASHES = {
    'x86_64-linux': 'b761e3a0721dbae9c09a0059e5fdb2bf917d1b4a8a7b430fb3b5aafb0984b2c4',
    'arm64-linux': 'f7e243dff54d60bcc576e94d6166b69f410f2500ae4a9ceef34315be10e77971',
    'arm64-macos': '9c59398106b417f8f14913380fdf0097a8cc0ff4af9eb3ce0065a859e88d49e9',
    'x86_64-macos': '87d27fa8adc68dee59bfbf2e22a6d34ef717c34d6bf1d8af2a56fc929d9ce0eb',
}
LICENSES = {
    'pyodide': ('https://raw.githubusercontent.com/pyodide/pyodide/0.29.3/LICENSE',
                '1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5'),
    'cpython': ('https://raw.githubusercontent.com/python/cpython/v3.13.2/LICENSE',
                '78b12c3a81360b357002334f0e70ea0e92eebf7a9b358805c03c48484945f3bb'),
    'wasi-libc': ('https://raw.githubusercontent.com/WebAssembly/wasi-libc/2e6fb9d8ee0c/LICENSE',
                  '2711a8b5a5cdfef0e639f96c1aca12ae23d7d64a02d0507f1bdf14d2b27bbc3a'),
    'compiler-rt': ('https://raw.githubusercontent.com/llvm/llvm-project/895aa2c896ad/compiler-rt/LICENSE.TXT',
                    '1a8f1058753f1ba890de984e48f0242a3a5c29a6a8f2ed9fd813f36985387e8d'),
}
PYODIDE_FILES = ('pyodide.mjs', 'pyodide-lock.json', 'pyodide.asm.js', 'pyodide.asm.wasm', 'python_stdlib.zip')
WASI_FILES = ('debug.js', 'fd.js', 'fs_mem.js', 'fs_opfs.js', 'index.js', 'strace.js', 'wasi.js', 'wasi_defs.js')
COMPILER_FILES = (
    'tools/yonaki/preview/compiler.py', 'tools/yonaki/build.py', 'tools/yonaki/script.py',
    'tools/yonaki/font.py', 'tools/yonaki/asset_codec.py', 'tools/yonaki/romfix.py',
    'assets/shinonome/shnm7x14r.bdf', 'assets/shinonome/shnmk14.bdf',
    'src/yonaki/yonaki.s', 'src/yonaki/ui.inc', 'src/yonaki/vm.inc', 'src/yonaki/frame.inc',
    'src/yonaki/save.inc', 'src/yonaki/text.inc', 'src/yonaki/pic.inc', 'src/yonaki/audio.inc',
    'asminc/longbranch.mac',
)
PUBLIC_FILES = (
    'emulator.js', 'snes-rust.wasm', 'yonaki/compile-worker.js', 'yonaki/rom-preview.js',
    'yonaki/compiler.zip', 'yonaki/ca65.wasm', 'yonaki/ld65.wasm',
    *(f'yonaki/pyodide/{name}' for name in PYODIDE_FILES),
    *(f'yonaki/wasi/{name}' for name in WASI_FILES),
    *(f'licenses/{name}.txt' for name in (*LICENSES, 'snes-rust', 'snes-rust-crates', 'cc65', 'shim-mit', 'shim-apache', 'shinonome')),
)


def download(name, url, digest):
    path = CACHE / name
    if not path.exists():
        with urllib.request.urlopen(url, timeout=120) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f'Unexpected SHA-256 for {name}')
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            staged = Path(temporary) / name
            staged.write_bytes(data)
            staged.rename(path)
    elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f'Unexpected cached SHA-256 for {path}')
    return path


def source_tree(name, url, digest, top):
    path = CACHE / top
    if not path.exists():
        archive = download(name, url, digest)
        with tempfile.TemporaryDirectory(dir=CACHE) as temp, tarfile.open(archive) as tar:
            tar.extractall(temp, filter='data')
            (Path(temp) / top).rename(path)
    return path


def rust_crate_licenses(cargo, manifest):
    metadata = json.loads(subprocess.check_output(
        [cargo, 'metadata', '--locked', '--manifest-path', manifest, '--format-version', '1',
         '--filter-platform', 'wasm32-unknown-unknown'],
    ))
    active = {node['id'] for node in metadata['resolve']['nodes']}
    notices = []
    for package in sorted(metadata['packages'], key=lambda item: item['name']):
        if not package['source'] or package['id'] not in active:
            continue
        directory = Path(package['manifest_path']).parent
        paths = sorted(path for path in directory.iterdir()
                       if path.is_file() and path.name.startswith(('LICENSE', 'NOTICE', 'COPYING')))
        if package['license_file']:
            paths = sorted(set(paths) | {directory / package['license_file']})
        if not paths:
            raise ValueError(f"No license files for {package['name']}")
        notices.append(f"{package['name']} {package['version']} ({package['license']})")
        for path in paths:
            notices.extend([path.name, path.read_text(encoding='utf-8').strip(), ''])
    return '\n'.join(notices)


def stage(site):
    CACHE.mkdir(parents=True, exist_ok=True)
    cc = json.loads((ROOT / 'tools/dependencies.json').read_text())['cc65']
    cc65 = source_tree('cc65.tar.gz', cc['url'], cc['sha256'], cc['directory'])
    snes = source_tree(
        'snes-rust.tar.gz', f'https://codeload.github.com/takahirox/snes-rust/tar.gz/{SNES_RUST}',
        '15cf2e11eb94cc291c9354bc98d29b335ec264461e47009c76b7c1c3c91b2652', f'snes-rust-{SNES_RUST}',
    )
    arch = {'aarch64': 'arm64', 'AMD64': 'x86_64'}.get(platform.machine(), platform.machine())
    system = {'Darwin': 'macos', 'Linux': 'linux'}.get(platform.system())
    host = f'{arch}-{system}'
    if host not in SDK_HASHES:
        raise ValueError(f'Unsupported site build platform {host}')
    sdk = f'wasi-sdk-{SDK}.0-{host}'
    wasi = source_tree(f'{sdk}.tar.gz', f'https://github.com/WebAssembly/wasi-sdk/releases/download/wasi-sdk-{SDK}/{sdk}.tar.gz',
                       SDK_HASHES[host], sdk)
    cargo = os.environ.get('CARGO', 'cargo')
    subprocess.run([cargo, 'build', '--manifest-path', snes / 'Cargo.toml', '--locked', '--release',
                    '-p', 'snes-wasm', '--target', 'wasm32-unknown-unknown', '--target-dir', snes / 'target'], check=True)
    subprocess.run(['make', '-s', '-C', cc65 / 'src', '-j', str(min(8, os.cpu_count() or 1)), 'ca65', 'ld65',
                    f'CC={wasi / "bin/clang"}', f'AR={wasi / "bin/llvm-ar"}', 'BUILD_ID=V2.19',
                    'EXE_SUFFIX=.wasm', 'PREFIX=/', 'LDFLAGS=-Wl,--strip-all',
                    'USER_CFLAGS=-D_WASI_EMULATED_SIGNAL -D_WASI_EMULATED_PROCESS_CLOCKS',
                    'LDLIBS=-lwasi-emulated-signal -lwasi-emulated-process-clocks'], check=True)

    npm = CACHE / 'npm'
    npm.mkdir(exist_ok=True)
    for name in ('package.json', 'package-lock.json'):
        shutil.copyfile(PREVIEW / name, npm / name)
    subprocess.run(['npm', 'ci', '--ignore-scripts'], cwd=npm, check=True)
    packages = npm / 'node_modules'
    shim = packages / '@bjorn3/browser_wasi_shim'
    files = {
        'emulator.js': ROOT / 'tools/emulator/emulator.js',
        'snes-rust.wasm': snes / 'target/wasm32-unknown-unknown/release/snes_wasm.wasm',
        'yonaki/compile-worker.js': PREVIEW / 'compile-worker.js',
        'yonaki/rom-preview.js': PREVIEW / 'rom-preview.js',
        'yonaki/ca65.wasm': cc65 / 'bin/ca65.wasm',
        'yonaki/ld65.wasm': cc65 / 'bin/ld65.wasm',
        **{f'yonaki/pyodide/{name}': packages / 'pyodide' / name for name in PYODIDE_FILES},
        **{f'yonaki/wasi/{name}': shim / 'dist' / name for name in WASI_FILES},
        **{f'licenses/{name}.txt': download(f'{name}-license', *pin) for name, pin in LICENSES.items()},
        'licenses/snes-rust.txt': snes / 'LICENSE',
        'licenses/cc65.txt': cc65 / 'LICENSE',
        'licenses/shim-mit.txt': shim / 'LICENSE-MIT',
        'licenses/shim-apache.txt': shim / 'LICENSE-APACHE',
        'licenses/shinonome.txt': ROOT / 'assets/shinonome/LICENSE',
    }
    notices = site / 'licenses/snes-rust-crates.txt'
    notices.parent.mkdir(parents=True, exist_ok=True)
    notices.write_text(rust_crate_licenses(cargo, snes / 'Cargo.toml'), encoding='utf-8')
    assert set(files) | {'yonaki/compiler.zip', 'licenses/snes-rust-crates.txt'} == set(PUBLIC_FILES)
    for name, source in files.items():
        dest = site / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
    with zipfile.ZipFile(site / 'yonaki/compiler.zip', 'w') as archive:
        for name in COMPILER_FILES:
            root = cc65 if name.startswith('asminc/') else ROOT
            archive.writestr(zipfile.ZipInfo(name), (root / name).read_bytes(), zipfile.ZIP_DEFLATED)


if __name__ == '__main__':
    stage(Path(sys.argv[1]))
