"""Glyphs of 夜鳴き鐘: M+ BITMAP FONTS 12-dot Gothic (free, assets/mplus), 12 x 13 px full width, 6 px ASCII."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
FONT_K = ROOT / 'assets/mplus/mplus_j12r.bdf'
FONT_A = ROOT / 'assets/mplus/mplus_f12r.bdf'
WIDTH = 12              # px: the advance of a full-width glyph (ASCII: half)
HEIGHT = 13             # rows of a glyph

# characters that the scenario may use but JIS X 0208 spells differently
MAP = {'—': '―', '–': '―', '～': '〜', '－': '−', '〰': '〜', '･': '・', '･': '・', '　': '　'}

# glyphs drawn here (not in JIS X 0208), WIDTH x HEIGHT, '#' = ink
CUSTOM = {
    '▸': ['............', '...#........', '...##.......', '...###......', '...####.....', '...#####....',
          '...######...', '...#####....', '...####.....', '...###......', '...##.......', '...#........',
          '............'],
}


def load_bdf(path, rowbytes):
    glyphs = {}
    enc = bits = None
    for line in path.read_text(encoding='latin-1').splitlines():
        if line.startswith('ENCODING'):
            enc = int(line.split()[1])
        elif line == 'BITMAP':
            bits = []
        elif line == 'ENDCHAR':
            glyphs[enc] = bits
            bits = None
        elif bits is not None:
            bits.append(int(line, 16) << (16 - 8 * rowbytes))
    return glyphs


class FontError(Exception):
    pass


class Font:
    def __init__(self):
        self.k = load_bdf(FONT_K, 2)
        self.a = load_bdf(FONT_A, 1)

    @staticmethod
    def norm(ch):
        return MAP.get(ch, ch)

    @staticmethod
    def width(ch):
        return WIDTH // 2 if ord(ch) < 0x80 else WIDTH

    def has(self, ch):
        try:
            self.rows(ch)
            return True
        except FontError:
            return False

    def rows(self, ch):
        """HEIGHT rows of 16-bit masks, bit 15 = leftmost pixel."""
        if ch in CUSTOM:
            return [int(r.replace('#', '1').replace('.', '0').ljust(16, '0'), 2) for r in CUSTOM[ch]]
        if ch == '　':
            return [0] * HEIGHT
        o = ord(ch)
        if o < 0x80:
            if o < 0x20 or o not in self.a:
                raise FontError(f'no half-width glyph for {ch!r}')
            return list(self.a[o])
        try:
            jis = ch.encode('iso2022_jp')
        except UnicodeEncodeError:
            raise FontError(f'character {ch!r} (U+{o:04X}) is not in JIS X 0208')
        if not (jis[:3] == b'\x1b$B' and len(jis) == 8):
            raise FontError(f'character {ch!r} (U+{o:04X}) is not a full-width JIS X 0208 glyph')
        code = jis[3] << 8 | jis[4]
        if code not in self.k:
            raise FontError(f'no glyph for {ch!r} (JIS {code:04X})')
        return list(self.k[code])
