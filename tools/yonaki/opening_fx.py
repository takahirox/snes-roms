"""The moving pictures of 夜鳴き鐘's opening, made at build time (docs/yonaki/ENGINE.md, Opening).

Ink pictures (anim_picture): pixels come up one after another by palette animation.  Every animated pixel has a
time t (an animation frame) and its colours before (off) and after (on); pixels sharing a time and a colour pair
share a palette entry, and each animation frame is the 15-bit colours of those entries.  The engine plays the
frames a segment at a time (@fx play N: N display frames a step).
  credit      作 and takahirox written stroke by stroke, then (the second segment) the red seal is stamped
  title_ink   the title 夜鳴き鐘 written stroke by stroke on black where it stands on the title picture
  yumen       black hair spreading over the water of the bath
A stroke is a connected part of the glyph mask; the brush travels along it from its upper-left end (the distance
inside the stroke), and the strokes follow each other in reading order (stroke_times).

The bell's toll (wave): HDMA tables of BG1HOFS, one a frame, a band of waves running up and down from the bell.
Rain (rain_tiles, RAIN_PAL): a 128x64 2bpp pattern of streaks for BG2, scrolled every frame by the engine, and its
three colours at 16 levels (the rain comes and goes).
"""
import collections, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/vendor/pylib'))
sys.path.insert(0, str(ROOT / 'tools/yonaki'))
import numpy as np                        # noqa: E402
from PIL import Image, ImageFilter        # noqa: E402
import pictures                           # noqa: E402
import logo                               # noqa: E402

W, H = pictures.W, pictures.H
LOGO = ROOT / 'assets/yonaki/logo'
BANK = 0x8000
WET = [0.30, 0.65, 1.18, 1.10, 1.04, 1.0]          # ink: a fresh stroke comes up a little brighter, then settles
SOFT = [0.25, 0.5, 0.75, 1.0]                      # hair: comes up over a few frames
OFF_WEIGHT = 3.0


class FxError(Exception):
    pass


# ------------------------------------------------------------------ palette animation
def _kmeans(x, k, rounds=12):
    """Rows of x -> k centres (fewer when x has fewer distinct rows) and the label of every row."""
    uniq = np.unique(x, axis=0)
    if len(uniq) <= k:
        lab = np.array([np.nonzero((uniq == r).all(1))[0][0] for r in x])
        return uniq, lab
    order = np.argsort(x @ np.linspace(1, 2, x.shape[1]))
    cen = x[order[np.linspace(0, len(x) - 1, k).astype(int)]].astype(float)
    for _ in range(rounds):
        lab = ((x[:, None, :] - cen[None]) ** 2).sum(2).argmin(1)
        for j in range(k):
            if (lab == j).any():
                cen[j] = x[lab == j].mean(0)
    lab = ((x[:, None, :] - cen[None]) ** 2).sum(2).argmin(1)
    return cen, lab


def anim_picture(base, static, t, off, on, curve, ends, clusters):
    """base (H, W, 3): the picture under everything, in `static` colours (dithered); t (H, W) int: the frame a
    pixel comes up (-1: static); off / on (H, W, 3): its colours before and after; curve: the weights of on over
    the first frames from t (then 1); ends: the last frame of each segment but the last; clusters: colour pairs at
    most per time.  -> a picture dict with anim = dict(base CGRAM index, count, segments [(frames, bytes)])."""
    pal = pictures.make_palette(base, static)
    p = len(pal)
    idx = pictures.dither(base, pal) if p > 1 else np.zeros((H, W), int)
    m = t >= 0
    feats = np.concatenate([off[m] * OFF_WEIGHT, on[m]], 1)    # the colour before shows longest: matched closer
    times = t[m]
    budget = pictures.COLORS - p
    tlist = sorted(set(times.tolist()))
    for c in range(clusters, 0, -1):          # the colour pairs of each time clustered on their own
        lab = np.zeros(len(times), int)
        cen = []
        for tv in tlist:
            sel = np.flatnonzero(times == tv)
            cc, ll = _kmeans(feats[sel], c)
            used, ll = np.unique(ll, return_inverse=True)       # (an empty cluster gets no entry)
            lab[sel] = ll + len(cen)
            cen.extend(cc[used])
        if len(cen) <= budget:
            break
    else:
        raise FxError(f'{len(tlist)} times do not fit {budget} colours')
    cen = np.array(cen)
    et = np.array([times[lab == j][0] for j in range(len(cen))])
    idx[m] = p + lab
    eoff, eon = cen[:, :3] / OFF_WEIGHT, cen[:, 3:]
    nframes = int(times.max()) + len(curve) + 1
    wts = np.concatenate([np.array(curve, float), [1.0]])

    def colours(f):
        d = f - et
        w = np.where(d < 0, 0.0, wts[np.clip(d, 0, len(curve))])
        return np.clip(eoff + (eon - eoff) * w[:, None], 0, 255)
    frames = [pictures.palette_words(colours(f))[:len(cen)] for f in range(nframes)]
    words = pictures.palette_words(pal)[:p] + frames[0]
    segs, start = [], 1
    for end in list(ends) + [nframes - 1]:
        data = b''.join(np.array(fr, '<u2').tobytes() for fr in frames[start:end + 1])
        if not 0 < end + 1 - start < 256 or len(data) > BANK:
            raise FxError(f'animation segment of frames {start}-{end} ({len(data)} bytes) does not fit')
        segs.append((end + 1 - start, data))
        start = end + 1
    full = np.concatenate([pal, colours(nframes - 1)])
    _, shown = pictures.to_snes(full)
    return dict(tiles=pictures.tiles8(idx), palette=words + [0] * (pictures.COLORS - len(words)),
                preview=shown[idx].astype(np.uint8),
                anim=dict(base=16 + p, count=len(cen), segments=segs), frame_rgb=lambda f: pictures.to_snes(
                    np.concatenate([pal, colours(min(f, nframes - 1))]))[1][idx].astype(np.uint8),
                stats=dict(static_colours=p, anim_colours=len(cen), frames=nframes, clusters=c))


# ------------------------------------------------------------------ strokes
def _labels(mask):
    """8-connected parts of a boolean mask -> list of flat index arrays."""
    h, w = mask.shape
    flat = mask.ravel().tolist()
    seen = bytearray(len(flat))
    parts = []
    for s in np.flatnonzero(mask).tolist():
        if seen[s]:
            continue
        seen[s] = 1
        q = collections.deque([s])
        part = []
        while q:
            i = q.popleft()
            part.append(i)
            y, x = divmod(i, w)
            for dy in (-1, 0, 1):
                yy = y + dy
                if 0 <= yy < h:
                    for dx in (-1, 0, 1):
                        xx = x + dx
                        if 0 <= xx < w:
                            j = yy * w + xx
                            if flat[j] and not seen[j]:
                                seen[j] = 1
                                q.append(j)
        parts.append(np.array(part))
    return parts


def _travel(part, w, start):
    """Distance (8-neighbour steps) from start to every pixel of the part (flat indices)."""
    inside = set(part.tolist())
    dist = {start: 0}
    q = collections.deque([start])
    while q:
        i = q.popleft()
        y, x = divmod(i, w)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                j = (y + dy) * w + x + dx
                if j in inside and j not in dist:
                    dist[j] = dist[i] + 1
                    q.append(j)
    return np.array([dist[i] for i in part.tolist()], float)


def stroke_times(mask, order, gap=0.25, min_px=12):
    """Boolean mask -> time of every pixel (-1 outside) from 0 to 1: the parts written one after another in the
    order of order(top, left, bottom, right) (sorted ascending), each from its upper-left end, a pause of `gap`
    of an average part between two; parts under min_px pixels come with the part nearest to them."""
    h, w = mask.shape
    parts = _labels(mask)
    big = [p for p in parts if len(p) >= min_px]
    info = []
    for p in big:
        ys, xs = np.divmod(p, w)
        info.append((order(ys.min(), xs.min(), ys.max(), xs.max()), p, ys, xs))
    info.sort(key=lambda r: r[0])
    t = np.full(h * w, -1.0)
    clock = 0.0
    lens = []
    for _, p, ys, xs in info:
        start = int(p[np.argmin(xs + ys)])
        d = _travel(p, w, start)
        lens.append(d.max() + 1)
    pause = gap * (sum(lens) / len(lens))
    for (_, p, ys, xs), n in zip(info, lens):
        start = int(p[np.argmin(xs + ys)])
        t[p] = clock + _travel(p, w, start)
        clock += n + pause
    t /= max(1.0, clock - pause)
    for p in parts:                      # dots and specks: with the nearest pixel already timed
        if len(p) < min_px:
            ys, xs = np.divmod(p, w)
            done = np.flatnonzero(t >= 0)
            dy, dx = np.divmod(done, w)
            k = np.argmin((dy - ys.mean()) ** 2 + (dx - xs.mean()) ** 2)
            t[p] = t[done[k]]
    return t.reshape(h, w)


def _downsample_time(t, cov_hi, f):
    """Times at f times the resolution -> the coverage-weighted mean time of each block (-1 where none)."""
    h, w = t.shape
    m = (t >= 0) * cov_hi
    num = (np.where(t >= 0, t, 0) * m).reshape(h // f, f, w // f, f).sum((1, 3))
    den = m.reshape(h // f, f, w // f, f).sum((1, 3))
    return np.where(den > 0, num / np.maximum(den, 1e-9), -1.0)


def _spread_time(t, reach):
    """Pixels without a time take the earliest time within `reach` px (outline, glow and shadow pixels)."""
    t = t.copy()
    inf = 1e9
    for _ in range(reach):
        v = np.where(t >= 0, t, inf)
        p = np.pad(v, 1, constant_values=inf)
        n = np.min([p[1 + dy:1 + dy + t.shape[0], 1 + dx:1 + dx + t.shape[1]]
                    for dy in (-1, 0, 1) for dx in (-1, 0, 1)], 0)
        t = np.where((t < 0) & (n < inf), n, t)
    return t


def _levels(t, n):
    """Times 0..1 -> frames 0..n-1 (-1 stays -1)."""
    return np.where(t >= 0, np.round(np.clip(t, 0, 1) * (n - 1)), -1).astype(int)


# ------------------------------------------------------------------ the credit
INK = np.array([236, 230, 216], float)
GLOW = np.array([120, 104, 80], float)
SEAL = np.array([176, 30, 24], float)
CREDIT_FRAMES = 44                       # the writing
SEAL_SIZE = 19                           # px, after takahirox (SEAL_GAP px), its top SEAL_DROP px below the line's
SEAL_GAP, SEAL_DROP = 7, 2
NAME_FROM = 92                           # the screen row between 作 and takahirox


def _seal(rng, at):
    """The seal: a red square with rough edges and 鐘 cut out of it (it shows the black ground), (H, W) coverage,
    its upper-left corner at."""
    s = SEAL_SIZE * 4
    g = Image.open(LOGO / 'card_seal.png').convert('L').filter(ImageFilter.MaxFilter(9))
    m = np.asarray(g.resize((s - 16, s - 16), Image.LANCZOS), float) / 255
    sq = np.ones((s, s))
    edge = rng.random((s, s))
    for k in range(3):                    # worn edge: random bites one to three px deep (at 4x)
        sq[k, :] *= edge[k] > 0.25 * (3 - k)
        sq[-1 - k, :] *= edge[-1 - k] > 0.25 * (3 - k)
        sq[:, k] *= edge[:, k] > 0.25 * (3 - k)
        sq[:, -1 - k] *= edge[:, -1 - k] > 0.25 * (3 - k)
    sq[8:-8, 8:-8] *= 1 - m
    sq *= 0.82 + 0.18 * (rng.random((s, s)) > 0.12)      # the stamp's ink is uneven
    im = Image.fromarray((sq * 255).astype(np.uint8)).resize((SEAL_SIZE, SEAL_SIZE), Image.BOX)
    out = np.zeros((H, W))
    x, y = at
    out[y:y + SEAL_SIZE, x:x + SEAL_SIZE] = np.asarray(im, float) / 255
    return out


def credit():
    m4 = np.asarray(Image.open(LOGO / 'card_credit.png').convert('L'), float) / 255
    band = 30 * 4                         # the two lines: 作 above takahirox
    t4 = stroke_times(m4 > 0.35, lambda top, left, bottom, right: ((top + bottom) // 2 // band, left))
    cov = np.asarray(Image.fromarray((m4 * 255).astype(np.uint8)).resize((W, H), Image.BOX), float) / 255
    glow = np.asarray(Image.fromarray((cov * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3)), float) / 255
    t = _spread_time(_downsample_time(t4, m4, 4), 4)
    on = glow[..., None] * GLOW * 0.5
    on = on * (1 - cov[..., None]) + INK * cov[..., None]
    t = np.where(on.max(2) >= 6, _levels(t, CREDIT_FRAMES), -1)
    name = np.nonzero(cov[NAME_FROM:] > 0.3)          # the lower line: takahirox
    top = name[0].min() + NAME_FROM
    seal = _seal(np.random.default_rng(7), (name[1].max() + SEAL_GAP, top + SEAL_DROP))
    at = CREDIT_FRAMES + len(WET)         # the second segment: the seal at once
    s = seal > 0.05
    t[s] = at
    on[s] = SEAL * seal[s][:, None]
    off = np.zeros((H, W, 3))
    return anim_picture(np.zeros((H, W, 3)), 1, t, off, on, WET, [at - 1], 4)


# ------------------------------------------------------------------ the title written
TITLE_FRAMES = 72


def title_ink():
    """The title lettering as on the title picture (logo.logo_rgba at logo.title_pos), written on black."""
    arr, cell, rows = logo.title_cells()
    mask = arr > 90
    t_hi = np.full(arr.shape, -1.0)
    for i, (top, bottom) in enumerate(rows):          # each character in its own share of the time
        sub = stroke_times(mask[top:bottom], lambda tp, lf, bt, rt: (tp // (cell // 5), lf))
        n = len(rows)
        t_hi[top:bottom] = np.where(sub >= 0, (i + sub * 0.86) / n, -1)
    m = np.where(t_hi >= 0, 1.0, 0.0)
    tm = logo.layout(np.where(t_hi >= 0, t_hi, 0) * m, cell, rows)
    mm = logo.layout(m, cell, rows)
    t = np.where(mm > 0.02, tm / np.maximum(mm, 1e-9), -1.0)
    lg = logo.logo_rgba()
    a = lg[..., 3:4] / 255
    rgb = lg[..., :3] * a
    t = _spread_time(t, 5)
    x, y = logo.title_pos(lg)
    full_t = np.full((H, W), -1.0)
    on = np.zeros((H, W, 3))
    lh, lw = t.shape
    full_t[y:y + lh, x:x + lw] = t
    on[y:y + lh, x:x + lw] = rgb
    ft = np.where((full_t >= 0) & (on.max(2) >= 6), _levels(full_t, TITLE_FRAMES), -1)
    return anim_picture(np.zeros((H, W, 3)), 1, ft, np.zeros((H, W, 3)), on, WET, [], 3)


# ------------------------------------------------------------------ hair on the water
HAIR = np.array([10, 7, 6], float)
HAIR_FRAMES = 36
HAIR_HEAD = (126, 124, 17, 9)             # the head just under the surface: centre and radii (px)
FLATTEN = 0.62                            # the surface seen at an angle: vertical distances shrink
FLOW = -2.3                               # the direction the current carries the hair (radians, screen axes)


def _hair(rng, f=4):
    """The head and its hair spreading from it, at f times the resolution: coverage, and the time (0..1) every
    pixel darkens."""
    h, w = H * f, W * f
    cov = np.zeros((h, w))
    tim = np.full((h, w), 9.0)
    cx, cy, ax, ay = (v * f for v in HAIR_HEAD)

    def stamp(x, y, r, tt, a):
        k = int(np.ceil(r)) + 1
        ys, xs = np.mgrid[int(y) - k:int(y) + k + 1, int(x) - k:int(x) + k + 1]
        c = np.clip(r + 0.5 - np.hypot(xs - x, ys - y), 0, 1) * a
        ok = (ys >= 0) & (ys < h) & (xs >= 0) & (xs < w) & (c > 0)
        ys, xs, c = ys[ok], xs[ok], c[ok]
        cov[ys, xs] = 1 - (1 - cov[ys, xs]) * (1 - c)      # strands over strands darken
        tim[ys, xs] = np.minimum(tim[ys, xs], tt)
    # the head: a dark mass with a soft, ragged edge, from its middle out
    ys, xs = np.mgrid[0:h, 0:w]
    rr = np.hypot((xs - cx) / ax, (ys - cy) / ay)
    ang = np.arctan2(ys - cy, xs - cx)
    edge = 1 + 0.12 * np.sin(ang * 5 + 1.3) + 0.08 * np.sin(ang * 9 + 0.4)
    head = np.clip((edge - rr) * 4, 0, 1) * 0.92
    cov[:] = head
    tim[head > 0] = np.clip(rr[head > 0], 0, 1) * 0.18
    # bundles of strands fanning out behind and beside the head, bending with a slow current toward FLOW
    for _ in range(26):
        base = rng.uniform(-np.pi * 1.08, np.pi * 0.08)
        length = rng.uniform(70, 160) * f
        delay = 0.12 + rng.uniform(0, 0.16)
        lam1, lam2 = rng.uniform(40, 75) * f, rng.uniform(14, 22) * f
        a1, a2 = rng.uniform(0.18, 0.38), rng.uniform(0.02, 0.05)
        ph1, ph2 = rng.uniform(0, 6.3), rng.uniform(0, 6.3)
        for _ in range(int(rng.integers(6, 13))):
            th = base + rng.normal(0, 0.045)
            x = cx + np.cos(th) * ax * 0.8
            y = cy + np.sin(th) * ay * 0.8
            n_len = length * rng.uniform(0.7, 1.05)
            jit = rng.normal(0, 0.03)
            wid = rng.uniform(0.25, 0.45) * f
            alpha = rng.uniform(0.5, 0.8)
            s = 0.0
            while s < n_len:
                q = s / n_len
                a = th + jit + a1 * np.sin(ph1 + s / lam1 * 2 * np.pi) + a2 * np.sin(ph2 + s / lam2 * 2 * np.pi)
                a += 0.55 * q * np.angle(np.exp(1j * (FLOW - a)))
                x += np.cos(a) * f * 0.5
                y += np.sin(a) * f * 0.5 * FLATTEN
                s += f * 0.5
                if not (0 <= x < w and 0 <= y < h - 24 * f):
                    break
                stamp(x, y, wid * (1 - 0.55 * q), delay + (1 - delay) * (s / (160 * f)) ** 0.85, alpha * (1 - 0.5 * q))
    return cov, np.where(tim < 9, np.clip(tim, 0, 1), -1.0)


def yumen(path):
    """The water of the bath (the photo path) with a head under it and black hair spreading over it."""
    arr = pictures.photo_array(path)
    cov4, t4 = _hair(np.random.default_rng(11))
    cov = cov4.reshape(H, 4, W, 4).mean((1, 3))
    t = _downsample_time(t4, cov4, 4)
    on = arr * (1 - cov[..., None] * 0.95) + HAIR * cov[..., None] * 0.95
    t = np.where((cov > 0.1) & (t >= 0), _levels(t, HAIR_FRAMES), -1)
    return anim_picture(arr, 88, t, arr, on, SOFT, [], 4)


# ------------------------------------------------------------------ the bell's toll
WAVE_LINES = 224
WAVE_STRIDE = 452                           # two repeat blocks of 112 lines, the end, a pad byte
WAVE_FRAMES = 64
BELL_Y = 94                                 # screen line of the bell (the bell picture at screen y 16)


def wave(amplitude, speed=2.6, decay=26.0, band=14, length=9.0):
    """One toll: WAVE_FRAMES HDMA tables (BG1HOFS per line), two fronts running up and down from BELL_Y."""
    out = bytearray()
    y = np.arange(WAVE_LINES)
    for k in range(WAVE_FRAMES):
        d = np.abs(y - BELL_Y) - speed * k
        env = np.where(np.abs(d) < band, np.cos(np.pi * d / (2 * band)) ** 2, 0)
        off = np.round(amplitude * np.exp(-k / decay) * env * np.sin(2 * np.pi * d / length)).astype(int)
        off[(y < 16) | (y >= 208)] = 0
        words = (off & 0x3FF).astype('<u2')
        for half in (words[:112], words[112:]):
            out += bytes([0x80 | 112]) + half.tobytes()
        out += b'\x00\x00'
    assert len(out) == WAVE_FRAMES * WAVE_STRIDE
    return bytes(out)


WAVES = (3, 7)                              # @fx wave 1, @fx wave 2: the amplitude in px


# ------------------------------------------------------------------ rain
RAIN_W, RAIN_H = 128, 64
RAIN_DX, RAIN_DY = 1, 6                     # the pattern moves 1 px right and 6 px down a frame
RAIN = [(40, 46, 58), (78, 88, 104), (150, 160, 178)]     # a streak's tail, middle and head at full level


def rain_tiles(seed=5, count=26):
    """The 2bpp pattern (RAIN_W x RAIN_H, 8x8 tiles in rows of RAIN_W // 8): streaks along the motion, head below."""
    rng = np.random.default_rng(seed)
    px = np.zeros((RAIN_H, RAIN_W), int)
    for _ in range(count):
        x0, y0 = rng.uniform(0, RAIN_W), rng.uniform(0, RAIN_H)
        n = int(rng.integers(7, 15))
        for j in range(n):                  # j = 0 the tail
            yy = int(y0 + j) % RAIN_H
            xx = int(x0 + j * RAIN_DX / RAIN_DY) % RAIN_W
            c = 1 if j < n * 0.45 else 2 if j < n - 2 else 3
            px[yy, xx] = max(px[yy, xx], c)
    out = bytearray()
    for ty in range(RAIN_H // 8):
        for tx in range(RAIN_W // 8):
            for r in range(8):
                row = px[ty * 8 + r, tx * 8:tx * 8 + 8]
                p0 = sum(((v & 1) << (7 - i)) for i, v in enumerate(row))
                p1 = sum(((v >> 1 & 1) << (7 - i)) for i, v in enumerate(row))
                out += bytes([p0, p1])
    return bytes(out)


def rain_pal():
    """16 levels x the three colours (15-bit words), level 0 = black."""
    return [w for lv in range(16) for w in pictures.palette_words(np.array(RAIN, float) * lv / 15)[:3]]
