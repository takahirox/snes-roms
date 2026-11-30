"""Build a Yonaki preview ROM locally with the same compiler used by the browser."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from compiler import build, commands, compile_data, read_package
from romfix import finish

ROOT = build.ROOT
CC65 = ROOT / 'tools/vendor/cc65-2.19'


def build_rom(package, scenario, endings, output, target=None, symbols=None):
    if symbols is not None and symbols.resolve() == output.resolve():
        raise ValueError('Choose different paths for the ROM and symbols')
    if output.exists():
        raise FileExistsError(f'Output already exists: {output}')
    rom = build_preview(package, scenario, endings, target, symbols)
    with output.open('xb') as file:
        file.write(rom)


def build_preview(package, scenario, endings, target=None, symbols=None):
    (ROOT / 'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='yonaki-preview-', dir=ROOT / 'build') as directory:
        out = Path(directory)
        labels = compile_data(read_package(package), scenario, endings, out)
        if target is not None and target not in labels:
            raise ValueError(f'Unknown scenario label *{target}')
        assemble, link = commands(out.relative_to(ROOT).as_posix(), labels.get(target))
        assemble[assemble.index('asminc')] = str(CC65 / 'asminc')
        for executable, command in [('ca65', assemble), ('ld65', link)]:
            subprocess.run([CC65 / 'bin' / executable, *command], cwd=ROOT, check=True)
        rom = bytearray((out / 'yonaki.sfc').read_bytes())
        finish(rom)
        if symbols is not None:
            with symbols.open('xb') as file:
                file.write((out / 'labels.txt').read_bytes())
        return rom


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('scenario', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--endings', type=Path)
    parser.add_argument('--label', help='mark the first entry during route replay')
    parser.add_argument('--symbols', type=Path)
    args = parser.parse_args()
    try:
        build_rom(args.package, args.scenario, args.endings, args.output, args.label, args.symbols)
    except (OSError, ValueError, build.BuildError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')
