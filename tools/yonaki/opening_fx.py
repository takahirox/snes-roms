"""The moving pictures of 夜鳴き鐘's opening, made at build time (docs/yonaki/ENGINE.md, Opening).

Ink pictures (anim_picture): pixels come up one after another by palette animation.  Every animated pixel has a
time t (an animation frame) and its colours before (off) and after (on); pixels sharing a time and a colour pair
share a palette entry, and each animation frame is the 15-bit colours of those entries.  The engine plays the
frames when the script says (@fx play N: N display frames a step).
  title_ink   the title 夜鳴き鐘 written stroke by stroke on black where it stands on the title picture
  yumen       black hair spreading over the water of the bath
The title follows its stroke order: tools/yonaki/title_strokes.py traces every stroke as a path, each pixel of the
lettering goes with the first stroke whose body holds it (written_order), and a stroke comes up from its start to its
end, the strokes one after another.

The bell's toll (wave): HDMA tables of BG1HOFS, one a frame, a band of waves running up and down from the bell.
Rain (rain_tiles, RAIN_PAL): a 128x128 2bpp pattern of streaks for BG2, scrolled every frame by the engine, and its
three colours at 16 levels (the rain comes and goes).
"""
import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/vendor/pylib'))
sys.path.insert(0, str(ROOT / 'tools/yonaki'))
import numpy as np                        # noqa: E402
import pictures                           # noqa: E402
import logo                               # noqa: E402
import title_strokes                      # noqa: E402

W, H = pictures.W, pictures.H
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


def anim_picture(base, static, t, off, on, curve, clusters):
    """base (H, W, 3): the picture under everything, in `static` colours (dithered); t (H, W) int: the frame a
    pixel comes up (-1: static); off / on (H, W, 3): its colours before and after; curve: the weights of on over
    the first frames from t (then 1); clusters: colour pairs at most per time.  -> a picture dict with
    anim = dict(base CGRAM index, count (entries a frame sends), frames after the first, their colours (bytes),
    starts (per frame, the first entry it sends, from base))."""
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
    # a frame sends only a window of the entries: those that change (their time up to a frame of curve before:
    # entries are in time order), one frame more in case an upload waits a frame; the same size every frame
    n = len(cen)
    lo = [int(np.searchsorted(et, f - len(curve) - 1)) for f in range(1, nframes)]
    hi = [int(np.searchsorted(et, f, 'right')) for f in range(1, nframes)]
    size = max(max(h - l for l, h in zip(lo, hi)), 1)
    starts = [max(0, min(l, n - size)) for l in lo]
    words = pictures.palette_words(pal)[:p] + pictures.palette_words(colours(0))[:n]     # frame 0: the palette
    data = b''.join(np.array(pictures.palette_words(colours(f))[:n][s0:s0 + size], '<u2').tobytes()
                    for f, s0 in zip(range(1, nframes), starts))
    if not 0 < nframes - 1 < 256 or len(data) > BANK:
        raise FxError(f'animation of {nframes} frames ({len(data)} bytes) does not fit a bank')
    full = np.concatenate([pal, colours(nframes - 1)])
    _, shown = pictures.to_snes(full)
    return dict(tiles=pictures.tiles8(idx), palette=words + [0] * (pictures.COLORS - len(words)),
                preview=shown[idx].astype(np.uint8),
                anim=dict(base=16 + p, count=size, frames=nframes - 1, data=data, starts=starts), frame_rgb=lambda f: pictures.to_snes(
                    np.concatenate([pal, colours(min(f, nframes - 1))]))[1][idx].astype(np.uint8),
                stats=dict(static_colours=p, anim_colours=len(cen), frames=nframes, clusters=c))


# ------------------------------------------------------------------ strokes
def _near(px, path):
    """Points px (n, 2) -> their distance to the path (x, y)... and how far along it (0..1) the nearest point is."""
    path = np.array(path, float)
    best_d = np.full(len(px), 1e9)
    best_s = np.zeros(len(px))
    acc = 0.0
    for a, b in zip(path[:-1], path[1:]):
        ab = b - a
        n = float(ab @ ab)
        u = np.clip(((px - a) @ ab) / n, 0, 1)
        d = np.hypot(*(px - (a + u[:, None] * ab)).T)
        better = d < best_d
        best_d = np.where(better, d, best_d)
        best_s = np.where(better, acc + u * n ** 0.5, best_s)
        acc += n ** 0.5
    return best_d, best_s / acc


def _length(path):
    return float(np.hypot(*np.diff(np.array(path, float), axis=0).T).sum())


def _half_width(mask, path, step=4.0, reach=24):
    """Half the width of the stroke under a path: the median run of the mask across it (runs much longer than
    the median cross another stroke), 3..10 px."""
    path = np.array(path, float)
    runs = []
    for a, b in zip(path[:-1], path[1:]):
        d = (b - a) / np.hypot(*(b - a))
        nv = np.array([-d[1], d[0]])
        for u in np.arange(0, np.hypot(*(b - a)), step):
            q = a + d * u

            def inside(o):
                x, y = np.round(q + nv * o).astype(int)
                return 0 <= y < mask.shape[0] and 0 <= x < mask.shape[1] and mask[y, x]
            if not inside(0):
                continue
            lo = hi = 0
            while lo > -reach and inside(lo - 1):
                lo -= 1
            while hi < reach and inside(hi + 1):
                hi += 1
            runs.append(hi - lo + 1)
    if not runs:
        return 6.0
    runs = np.array(runs)
    med = np.median(runs)
    return float(np.clip(np.median(runs[runs <= med * 1.5]) / 2, 3, 10))


def written_order(mask, strokes):
    """A character's boolean mask and its strokes in writing order (title_strokes) -> for every pixel of the mask
    the stroke that writes it (the first stroke whose body holds it, else the nearest) and how far along that
    stroke it is (0..1); -1 / 0 outside the mask."""
    ys, xs = np.nonzero(mask)
    px = np.stack([xs, ys], 1).astype(float)
    near = [_near(px, p) for p in strokes]
    d = np.array([n[0] for n in near])
    s = np.array([n[1] for n in near])
    w = np.array([_half_width(mask, p) for p in strokes])[:, None]
    held = d <= w + 2
    k = np.where(held.any(0), np.argmax(held, 0), d.argmin(0))
    stroke = np.full(mask.shape, -1)
    along = np.zeros(mask.shape)
    stroke[ys, xs] = k
    along[ys, xs] = s[k, np.arange(len(k))]
    return stroke, along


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


# ------------------------------------------------------------------ the title written
STROKE_PX = 30          # mask px of a stroke a step (a stroke takes 1..STROKE_STEPS steps)
STROKE_STEPS = 5
STROKE_GAP = 1          # steps between two strokes
CHAR_GAP = 4            # steps between two characters


def title_ink():
    """The title lettering as on the title picture (logo.logo_rgba at logo.title_pos), written on black in its
    stroke order (title_strokes): each stroke from its start to its end in steps by its length, the strokes one
    after another."""
    arr, cell, rows = logo.title_cells()
    mask = arr > 90
    step = np.full(arr.shape, -1)
    clock = 0
    for i, ch in enumerate(title_strokes.TEXT):
        top = i * cell
        stroke, along = written_order(mask[top:top + cell], title_strokes.STROKES[ch])
        sub = np.full(stroke.shape, -1)
        for k, path in enumerate(title_strokes.STROKES[ch]):
            n = int(np.clip(round(_length(path) / STROKE_PX), 1, STROKE_STEPS))
            sel = stroke == k
            sub[sel] = clock + np.minimum((along[sel] * n).astype(int), n - 1)
            clock += n + STROKE_GAP
        clock += CHAR_GAP - STROKE_GAP
        step[top:top + cell] = sub
    # at the picture's size: the step of a pixel is the one that covers most of it
    cov = arr / 255
    best = np.zeros(logo.layout(cov, cell, rows).shape)
    t = np.full(best.shape, -1)
    for v in np.unique(step[step >= 0]):
        c = logo.layout(cov * (step == v), cell, rows)
        win = (c > best) & (c > 0.02)
        t[win] = v
        best = np.maximum(best, c)
    lg = logo.logo_rgba()
    a = lg[..., 3:4] / 255
    rgb = lg[..., :3] * a
    t = _spread_time(t.astype(float), 5).astype(int)
    x, y = logo.title_pos(lg)
    full_t = np.full((H, W), -1)
    on = np.zeros((H, W, 3))
    lh, lw = t.shape
    full_t[y:y + lh, x:x + lw] = t
    on[y:y + lh, x:x + lw] = rgb
    ft = np.where((full_t >= 0) & (on.max(2) >= 6), full_t, -1)
    return anim_picture(np.zeros((H, W, 3)), 1, ft, np.zeros((H, W, 3)), on, WET, 2)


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
    return anim_picture(arr, 88, t, arr, on, SOFT, 4)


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
RAIN_W, RAIN_H = 128, 128
RAIN_DX, RAIN_DY = 8, 48                    # in 1/16 px: the pattern moves 0.5 px right and 3 px down a frame
RAIN = [(24, 28, 36), (46, 52, 66), (84, 92, 110)]        # a streak's tail, middle and head at full level
DEPTHS = ((14, (5, 9), 1), (12, (9, 15), 2), (7, (15, 24), 3))   # far to near: count, length range, brightest colour


def rain_tiles(seed=5):
    """The 2bpp pattern (RAIN_W x RAIN_H, 8x8 tiles in rows of RAIN_W // 8): thin streaks along the motion, head
    below; far ones short and dim, near ones longer and brighter (one layer, so the depth is only in the look)."""
    rng = np.random.default_rng(seed)
    px = np.zeros((RAIN_H, RAIN_W), int)
    for count, (lo, hi), top in DEPTHS:
        for _ in range(count):
            x0, y0 = rng.uniform(0, RAIN_W), rng.uniform(0, RAIN_H)
            n = int(rng.integers(lo, hi))
            for j in range(n):              # j = 0 the tail
                yy = int(y0 + j) % RAIN_H
                xx = int(x0 + j * RAIN_DX / RAIN_DY) % RAIN_W
                f = (j + 1) / n
                c = min(top, 1 if f < 0.5 else 2 if f < 0.85 else 3)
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
