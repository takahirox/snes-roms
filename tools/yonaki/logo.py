"""The title logo 夜鳴き鐘: the brush lettering of assets/yonaki/logo/yonakigane_mask.png (Yuji Syuku), written
vertically, with a cold pale fill, a dark outline and a soft shadow.  It is composited into the title photo before
quantizing (pictures.titled), so it gets the photo's 240 colours; tools/yonaki/opening_fx.py writes the same lettering
stroke by stroke on black at the same place (title_ink).
"""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/vendor/pylib'))
import numpy as np                       # noqa: E402
from PIL import Image, ImageFilter       # noqa: E402

SIZE = 46            # px per character
GAP = 0              # px between the characters' kept rows
PAD = 6              # px around the lettering for the outline and the shadow
MASK = ROOT / 'assets/yonaki/logo/yonakigane_mask.png'


def title_cells():
    """The title mask (0..255, emboldened a little at its resolution), the cell size and, per character, the rows
    (top, bottom) of the mask it keeps."""
    m = Image.open(MASK).convert('L').filter(ImageFilter.MaxFilter(3))
    arr = np.asarray(m, float)
    cell = m.width
    rows = []
    for i in range(m.height // cell):
        ys = np.nonzero(arr[i * cell:(i + 1) * cell].max(1) > 0)[0]
        rows.append((i * cell + max(0, ys.min() - 8), i * cell + min(cell, ys.max() + 8)))
    return arr, cell, rows


def layout(arr, cell, rows, size=SIZE):
    """A full-height array of the mask's resolution -> the kept rows of each character resampled to size px wide
    (BOX: an average), stacked GAP px apart, PAD px of margin."""
    cells = []
    for top, bottom in rows:
        im = Image.fromarray(np.ascontiguousarray(arr[top:bottom], np.float32), 'F')
        cells.append(np.asarray(im.resize((size, max(1, round((bottom - top) * size / cell))), Image.BOX), float))
    out = np.zeros((sum(c.shape[0] for c in cells) + GAP * (len(cells) - 1), size))
    y = 0
    for c in cells:
        out[y:y + c.shape[0]] = c
        y += c.shape[0] + GAP
    return np.pad(out, PAD)


def coverage():
    arr, cell, rows = title_cells()
    return np.clip(layout(arr / 255, cell, rows), 0, 1)


def logo_rgba():
    cov = coverage()
    h, w = cov.shape
    # outline: the coverage grown by about 1.5 px
    im = Image.fromarray((cov * 255).astype(np.uint8))
    outline = np.asarray(im.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(0.7)), float) / 255
    shadow = np.asarray(im.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2.5)), float) / 255
    shadow = np.roll(np.roll(shadow, 2, 0), 1, 1)
    # fill: pale silver-blue at the top of each stroke area to white-ish, slightly darker toward the bottom
    yy = np.linspace(0, 1, h)[:, None]
    fill = np.stack([np.full((h, w), 1.0) * (236 - 40 * yy), np.full((h, w), 1.0) * (240 - 30 * yy),
                     np.full((h, w), 1.0) * (250 - 6 * yy)], 2)
    dark = np.array([6, 8, 22], float)
    pre = np.zeros((h, w, 3))          # premultiplied colour
    alpha = np.zeros((h, w))
    for a, c in ((shadow * 0.8, dark), (outline, dark * 0.6), (cov, fill)):
        c = c if np.ndim(c) == 3 else np.broadcast_to(c, (h, w, 3))
        pre = pre * (1 - a[..., None]) + c * a[..., None]
        alpha = alpha * (1 - a) + a
    rgb = pre / np.maximum(alpha[..., None], 1e-6)
    return np.concatenate([np.clip(rgb, 0, 255), (alpha * 255)[..., None]], 2).astype(np.uint8)


def title_pos(lg, w=256, h=192):
    """Where the logo stands on the title picture (the right of the photo, a little above the middle)."""
    return w - lg.shape[1] - 14, max(0, (h - lg.shape[0]) // 2 - 4)


if __name__ == '__main__':
    lg = logo_rgba()
    out = ROOT / 'build/yonaki/logo.png'
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(lg).save(out)
    big = Image.fromarray(lg)
    bg = Image.new('RGBA', big.size, (60, 60, 70, 255))
    bg.alpha_composite(big)
    bg.resize((big.width * 3, big.height * 3), Image.NEAREST).save(ROOT / 'build/yonaki/logo_x3.png')
    print(lg.shape)
