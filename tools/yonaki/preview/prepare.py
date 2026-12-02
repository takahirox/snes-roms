"""Create a local, deterministic .yonaki-preview.zip from this Yonaki checkout."""
import argparse
import json
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import build
from compiler import PACKAGE_VERSION, encode_bytes


def without_preview(image):
    result = {key: image[key] for key in ('tiles', 'palette', 'tints', 'mask', 'w', 'h', 'x', 'top', 'stats')
              if key in image}
    if 'anim' in image:
        result['anim'] = {key: image['anim'][key] for key in ('data', 'base', 'count', 'starts', 'parts')}
    return result


def prepare(output, backgrounds=None, silhouettes=None):
    builder = build.Builder(argparse.Namespace(
        scenario=build.ROOT / 'data/yonaki/scenario', endings=None, strict=False,
    ))
    catalog = builder.load_assets()
    builder.title_bg = next((name for name in build.TITLE_BGS if name in builder.bg_files), None)
    if backgrounds is not None:
        keep = {build.REGISTER_BG, build.SHIORI_BG, builder.title_bg, *backgrounds}
        builder.bg_files.intersection_update(keep)
    staged = builder.staged_names()
    if silhouettes is not None:
        builder.sil_files.intersection_update(silhouettes)
        staged &= set(silhouettes)
    import pictures

    def picture(name, tint=False):
        return without_preview(builder.picture(name, tint))

    width = builder.owari_w()
    package = dict(
        version=PACKAGE_VERSION,
        # Only identifiers enter the package. Descriptions and generation prompts aren't needed.
        catalog={kind: sorted(catalog[kind]) for kind in ('bg', 'sil')},
        audio=builder.audio,
        builtin={name: picture(name) for name in ('black', 'white', '@title', *build.sc.OPENING_BG)},
        backgrounds={name: [picture(name), picture(name, True)] for name in sorted(builder.bg_files)},
        silhouettes={name: without_preview(builder.silhouette(name)) for name in sorted(builder.sil_files)},
        stages={name: without_preview(builder.silhouette('stage:' + name))
                for name in sorted(builder.stage_files)
                if name.split('/')[0] in builder.bg_files
                and name.split('/')[1] in builder.sil_files | staged},
        placeholder=without_preview(pictures.placeholder_silhouette()),
        owari=[builder.owari_tiles, builder.owari_h, width],
        glimpse=builder.glimpse_lines(),
    )
    encoded = json.dumps(package, default=encode_bytes, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    # An explicit member and epoch timestamp keep repeated exports byte-identical.
    with zipfile.ZipFile(output, 'x') as archive:
        archive.writestr(zipfile.ZipInfo('assets.json'), encoded.encode('utf-8'), compress_type=zipfile.ZIP_DEFLATED,
                         compresslevel=6)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--background', action='append', help='limit to these backgrounds plus the menu artwork')
    parser.add_argument('--silhouette', action='append', help='limit to these silhouettes')
    args = parser.parse_args()
    prepare(args.output, args.background, args.silhouette)
