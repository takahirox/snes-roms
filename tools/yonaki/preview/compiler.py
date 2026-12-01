"""Compile edited scripts with locally prepared Yonaki assets (native Python or Pyodide)."""
import argparse
import base64
import json
from pathlib import Path
import zipfile

import build

PACKAGE_VERSION = 2
MAX_PACKAGE = 96 * 1024 * 1024


def encode_bytes(value):
    if isinstance(value, bytes):
        return {'$bytes': base64.b64encode(value).decode('ascii')}
    raise TypeError(type(value))


def decode_bytes(value):
    if set(value) == {'$bytes'}:
        return base64.b64decode(value['$bytes'], validate=True)
    return value


def read_package(path):
    with zipfile.ZipFile(path) as archive:
        if archive.namelist() != ['assets.json']:
            raise build.BuildError('Select a Yonaki preview package made with prepare.py')
        if archive.getinfo('assets.json').file_size > MAX_PACKAGE:
            raise build.BuildError('Yonaki preview package is too large')
        package = json.loads(archive.read('assets.json'), object_hook=decode_bytes)
    if package.get('version') != PACKAGE_VERSION:
        raise build.BuildError('Regenerate the Yonaki preview package for this editor version')
    return package


class PreviewBuilder(build.Builder):
    def __init__(self, args, package):
        super().__init__(args)
        self.package = package

    def load_assets(self):
        self.audio = self.package['audio']
        self.bg_files = set(self.package['backgrounds'])
        self.sil_files = set(self.package['silhouettes'])
        self.stage_files = set(self.package['stages'])
        return self.package['catalog']

    def picture(self, name, tint):
        if name in self.package['builtin']:
            return self.package['builtin'][name]
        if name in self.bg_files:
            return self.package['backgrounds'][name][int(tint)]
        if name in (build.REGISTER_BG, build.SHIORI_BG) or self.args.allow_missing_art:
            return self.package['builtin']['black']
        raise build.BuildError(f'Background {name} is missing from the preview package')

    def glimpse_lines(self):
        return self.package['glimpse']

    def silhouette(self, name):
        if name.startswith('stage:'):
            return self.package['stages'][name[6:]]
        if name in self.sil_files:
            return self.package['silhouettes'][name]
        if self.args.allow_missing_art:
            return self.package['placeholder']
        raise build.BuildError(f'Silhouette {name} is missing from the preview package')

    def preview_image(self, asset, path):
        pass

    def owari_w(self):
        self.owari_tiles, self.owari_h, width = self.package['owari']
        return width


def compile_data(package, scenario, endings, out):
    build.OUT = Path(out).resolve()
    args = argparse.Namespace(
        scenario=scenario, endings=endings, allow_missing_art=False,
        strict=False, unknown_sound_error=True, quiet=True,
        benchmark_assets=False, omake_endings=build.OMAKE_ENDINGS, debug_start=False,
    )
    builder = PreviewBuilder(args, package)
    try:
        builder.run()
    except (build.BuildError, build.sc.ScriptError, build.fontmod.FontError) as error:
        details = '\n'.join(builder.diag.errors)
        raise ValueError(details or str(error)) from None
    return builder.addr


def commands(out, target=None):
    assemble = ['-g', '-I', '.', '-I', out, '-I', 'asminc',
                'src/yonaki/yonaki.s', '-o', f'{out}/yonaki.o']
    if target is not None:
        assemble[:0] = ['-D', f'PREVIEW_TARGET={target}']
    link = ['-C', f'{out}/yonaki.cfg', f'{out}/yonaki.o', '-o', f'{out}/yonaki.sfc',
            '-Ln', f'{out}/labels.txt']
    return assemble, link
