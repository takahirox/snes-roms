"""One-off: render the lettering of 夜鳴き鐘 into high-resolution coverage masks (images, not the font; only these
renderings are kept in the repository, in assets/yonaki/logo; the OFL permits using a font to make images, see
assets/yonaki/logo/README).

--brush YujiSyuku-Regular.ttf (Yuji Syuku, SIL Open Font License 1.1):
    yonakigane_mask.png  the title 夜鳴き鐘, one 256x256 cell per character stacked vertically (tools/yonaki/logo.py
                         styles it for the title picture; tools/yonaki/opening_fx.py writes it stroke by stroke)
    card_credit.png      the credit of the opening, 作 and takahirox, the whole 256x192 screen at four times the size
    card_seal.png        鐘, one 256x256 cell: the character of the red seal stamped under the credit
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
MAKER = 'takahirox'                  # the credit (作)
S = 4                                # the cards: 4x the 256x192 screen


def tracked(d, y, text, font, track):
    """text centred on the card at y (the middle of the line), track px between the letters"""
    ws = [d.textlength(c, font=font) for c in text]
    x = (256 * S - sum(ws) - track * (len(text) - 1)) / 2
    for c, w in zip(text, ws):
        d.text((x, y), c, fill=255, font=font, anchor='lm')
        x += w + track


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
    cell('鐘', ImageFont.truetype(path, 200)).save(OUT / 'card_seal.png')
    im = Image.new('L', (256 * S, 192 * S), 0)
    d = ImageDraw.Draw(im)
    tracked(d, 76 * S, '作', ImageFont.truetype(path, 22 * S), 0)
    tracked(d, 106 * S, MAKER, ImageFont.truetype(path, 24 * S), 2 * S)
    im.save(OUT / 'card_credit.png')


def owari(path):
    font = ImageFont.truetype(path, 224, index=0)          # face 0 = Noto Serif CJK JP
    assert font.getname()[0] == 'Noto Serif CJK JP', font.getname()
    cell('終', font).save(OUT / 'owari_mask.png')


if __name__ == '__main__':
    {'--brush': brush, '--owari': owari}[sys.argv[1]](sys.argv[2])
