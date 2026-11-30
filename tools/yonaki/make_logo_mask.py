"""One-off: render the lettering of 夜鳴き鐘 into high-resolution coverage masks (images, not the font; only these
renderings are kept in the repository, in assets/yonaki/logo; the OFL permits using a font to make images, see
assets/yonaki/logo/README).

--brush YujiSyuku-Regular.ttf (Yuji Syuku, SIL Open Font License 1.1):
    yonakigane_mask.png  the title 夜鳴き鐘, one 256x256 cell per character stacked vertically (tools/yonaki/logo.py
                         styles it for the title picture; tools/yonaki/opening_fx.py writes it stroke by stroke)
--owari NotoSerifCJK-Regular.ttc (Noto Serif CJK JP, SIL Open Font License 1.1):
    owari_mask.png       終 of the ending screen

usage: python3 -I tools/yonaki/make_logo_mask.py --brush PATH/TO/YujiSyuku-Regular.ttf
       python3 -I tools/yonaki/make_logo_mask.py --owari PATH/TO/NotoSerifCJK-Regular.ttc
"""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/vendor/pylib'))
from PIL import Image, ImageDraw, ImageFont

OUT = ROOT / 'assets/yonaki/logo'
TEXT = '夜鳴き鐘'
CELL = 256


def cell(ch, font):
    im = Image.new('L', (CELL, CELL), 0)
    ImageDraw.Draw(im).text((CELL // 2, CELL // 2), ch, fill=255, font=font, anchor='mm')
    return im


def brush(path):
    font = ImageFont.truetype(path, 224)
    assert font.getname()[0] == 'Yuji Syuku', font.getname()
    out = Image.new('L', (CELL, CELL * len(TEXT)), 0)
    for i, ch in enumerate(TEXT):
        out.paste(cell(ch, font), (0, CELL * i))
    out.save(OUT / 'yonakigane_mask.png')


def owari(path):
    font = ImageFont.truetype(path, 224, index=0)          # face 0 = Noto Serif CJK JP
    assert font.getname()[0] == 'Noto Serif CJK JP', font.getname()
    cell('終', font).save(OUT / 'owari_mask.png')


if __name__ == '__main__':
    {'--brush': brush, '--owari': owari}[sys.argv[1]](sys.argv[2])
