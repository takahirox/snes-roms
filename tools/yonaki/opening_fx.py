"""The moving pictures of 夜鳴き鐘's opening, made at build time (docs/yonaki/ENGINE.md, Opening).

Ink pictures (anim_picture): pixels come up one after another by palette animation.  Every animated pixel has a
time t (an animation frame) and its colours before (off) and after (on); pixels sharing a time and a colour pair
share a palette entry, and each animation frame is the 15-bit colours of those entries.  The engine plays the
frames when the script says (@fx play N: N display frames a step).
  title_ink   the title 夜鳴き鐘 written on black in its stroke order where it stands on the title picture
The title follows its stroke order: tools/yonaki/title_strokes.py traces every stroke as a path, each pixel of the
lettering goes with the first stroke whose body holds it (written_order), and a stroke comes up from its start to its
end, the strokes one after another.

Close-ups (CLOSE_UPS): parts of the photos seen in the lightning, cut from the sources at about twice the detail.
The bell's toll (wave): HDMA tables of BG1HOFS, one a frame, a band of waves running up and down from the bell.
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


# ------------------------------------------------------------------ close-ups
CLOSE_UPS = {                               # name: the photo and the box of it (x0, y0, x1, y1; 4:3)
    'inn_near': ('inn_storm', (700, 420, 1424, 963)),        # the lit entrance and its light on the wet stones
    'bell_near': ('bell', (200, 150, 900, 675)),             # the bell under the eaves
    'bath_near': ('oldbath_night', (440, 180, 1240, 780)),   # the old bath's water, steam over it
}


def close_up(name):
    src, box = CLOSE_UPS[name]
    return pictures.close_up(ROOT / f'assets/yonaki/src/bg/{src}.png', box)


# ------------------------------------------------------------------ the bell's toll
WAVE_LINES = 224
WAVE_STRIDE = 452                           # two repeat blocks of 112 lines, the end, a pad byte
WAVE_FRAMES = 64
BELL_Y = 116                                # screen line of the bell (bell_near at screen y 16)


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


WAVES = (6,)                                # @fx wave 1: the amplitude in px
