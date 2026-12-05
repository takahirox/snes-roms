"""The moving picture of 夜鳴き鐘's opening, made at build time (docs/yonaki/ENGINE.md, Opening).

Ink pictures (anim_picture): pixels come up one after another by palette animation.  Every animated pixel has a
time t (an animation frame) and its colours before (off) and after (on); pixels sharing a time and a colour pair
share a palette entry, and each animation frame is the 15-bit colours of those entries.  The engine plays the
frames when the script says, a part at a time (@fx play N: the next part, N display frames a step).
  title_ink   the title 夜鳴き鐘 written on black in its stroke order where it stands on the title picture (part 1),
              then ink running down from it (part 2)
The title follows its stroke order: tools/yonaki/title_strokes.py traces every stroke as a path, each pixel of the
lettering goes with the first stroke whose body holds it (written_order), and a stroke comes up from its start to its
end, the strokes one after another.
glimpse_lines: the figure under the bell that @fx glimpse leaves out of its white, as HDMA lines of window 1.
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


def anim_picture(base, static, t, off, on, curve, clusters, parts=()):
    """base (H, W, 3): the picture under everything, in `static` colours (dithered); t (H, W) int: the frame a
    pixel comes up (-1: static); off / on (H, W, 3): its colours before and after; curve: the weights of on over
    the first frames from t (then 1); clusters: colour pairs at most per time; parts: the frames where a later
    part starts (each @fx play plays one).  -> a picture dict with anim = dict(base CGRAM index, count (entries a
    frame sends), its colours (bytes, the frames after the first), starts (per frame, the first entry it sends, from
    base), parts (frames in each))."""
    pal = pictures.make_palette(base, static)
    p = len(pal)
    idx = pictures.dither(base, pal) if p > 1 else np.zeros((H, W), int)
    m = t >= 0
    feats = np.concatenate([off[m] * OFF_WEIGHT, on[m]], 1)    # the colour before shows longest: matched closer
    times = t[m]
    budget = pictures.COLORS - p
    sels = {tv: np.flatnonzero(times == tv) for tv in sorted(set(times.tolist()))}

    def split(tv, c):         # the colour pairs of a time clustered on their own (an empty cluster gets no entry)
        cc, ll = _kmeans(feats[sels[tv]], c)
        used, ll = np.unique(ll, return_inverse=True)
        return cc[used], ll
    got = {tv: split(tv, clusters) for tv in sels}
    merged = 0
    # over the budget: two times a frame apart come up together (the later a frame early), those that free the
    # most colours with the fewest pixels first
    while sum(len(g[0]) for g in got.values()) > budget:
        pairs = []
        for tv in sels:
            if tv + 1 in sels:
                both = np.concatenate([sels[tv], sels[tv + 1]])
                free = len(got[tv][0]) + len(got[tv + 1][0]) - min(clusters, len(np.unique(feats[both], axis=0)))
                pairs.append((-free, len(both), tv))
        if not pairs or min(pairs)[0] == 0:
            raise FxError(f'{len(sels)} times do not fit {budget} colours')
        tv = min(pairs)[2]
        sels[tv] = np.concatenate([sels[tv], sels.pop(tv + 1)])
        times[sels[tv]] = tv
        del got[tv + 1]
        got[tv] = split(tv, clusters)
        merged += 1
    tlist = sorted(sels)
    lab = np.zeros(len(times), int)
    cen = []
    for tv in tlist:
        cc, ll = got[tv]
        lab[sels[tv]] = ll + len(cen)
        cen.extend(cc)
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
    cuts = [1, *parts, nframes]
    if sorted(set(cuts)) != cuts:
        raise FxError(f'parts {parts} are not within the {nframes} frames')
    full = np.concatenate([pal, colours(nframes - 1)])
    _, shown = pictures.to_snes(full)
    return dict(tiles=pictures.tiles8(idx), palette=words + [0] * (pictures.COLORS - len(words)),
                preview=shown[idx].astype(np.uint8),
                anim=dict(base=16 + p, count=size, data=data, starts=starts,
                          parts=[b - a for a, b in zip(cuts, cuts[1:])]), frame_rgb=lambda f: pictures.to_snes(
                    np.concatenate([pal, colours(min(f, nframes - 1))]))[1][idx].astype(np.uint8),
                stats=dict(static_colours=p, anim_colours=len(cen), frames=nframes,
                           times_merged=merged))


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
    start = int(ft.max()) + len(WET) + 1        # the writing settled: the ink runs from here (part 2)
    _drips(ft, on, start)
    return anim_picture(np.zeros((H, W, 3)), 1, ft, np.zeros((H, W, 3)), on, WET, 2, parts=(start,))


# ------------------------------------------------------------------ the ink running down (title_ink, part 2)
DRIP_STEPS = 32         # steps of the running (@fx play 3: about 1.6 s)
# per character (top to bottom): where across it a drip leaves its lowest stroke (0 left .. 1 right), how far it
# runs (px; None: off the bottom of the picture) and its delay (steps)
DRIPS = [[(0.3, 18, 4), (0.75, 9, 10)],
         [(0.2, 14, 2), (0.65, 26, 6)],
         [(0.5, 12, 8)],
         [(0.15, 20, 0), (0.5, None, 0), (0.85, 12, 5)]]


def _drips(t, on, start):
    """Ink runs down from the lettering (t / on: its times and colours, changed in place): a drip leaves the
    lowest edge of a stroke near its place, 2 px wide with a bead at its end, fast at first and slowing; over
    other strokes it goes on unseen."""
    bright = on.max(2) >= 150
    ink = np.median(on[bright], 0)
    rows = np.flatnonzero(bright.any(1))
    gaps = np.flatnonzero(np.diff(rows) > 1)
    bands = np.split(rows, gaps + 1)            # the characters, top to bottom
    if len(bands) != len(DRIPS):
        raise FxError(f'{len(bands)} characters where the drips expect {len(DRIPS)}')
    cols = np.flatnonzero(bright.any(0))
    x0, x1 = cols.min(), cols.max()

    def put(y, x, step):
        if 0 <= y < H and 0 <= x < W and not bright[y, x]:
            t[y, x] = start + step
            on[y, x] = ink
    for band, drips in zip(bands, DRIPS):
        edge = bright[band[0]:band[-1] + 1] & ~bright[band[0] + 1:band[-1] + 2]
        for frac, length, delay in drips:
            want = x0 + frac * (x1 - x0)
            xs = [x for x in range(x0, x1 + 1) if edge[:, x].any()]
            x = min(xs, key=lambda x: abs(x - want))
            y = band[0] + int(np.flatnonzero(edge[:, x]).max())      # the lowest edge in that column
            n = H - 1 - y if length is None else length
            for d in range(1, n + 1):
                q = 1 - (1 - d / n) ** 0.5                            # fast at first, slowing
                step = delay + int(round(q * (DRIP_STEPS - 1 - delay)))
                for dx in ((-1, 0, 1, 2) if d <= 2 or d >= n - 2 and length else (0, 1)):
                    put(y + d, x + dx, step)


# ------------------------------------------------------------------ the figure in the white (@fx glimpse)
def glimpse_mask():
    """The figure @fx glimpse leaves black in its white: a temple bell on its rope and someone standing under it
    with long hair, in a robe to the ground; (H, W) bool, a single run on every row."""
    yy, xx = np.mgrid[0:H, 0:W].astype(float)
    cx = 120.0
    m = (abs(xx - cx) <= 1) & (yy < 20)                                       # the rope
    m |= (abs(xx - cx) <= 5) & (yy >= 18) & (yy < 24)                         # the loop on top
    top = np.clip((yy - 24) / 8, 0, 1) ** 0.5                                 # the bell: a round crown,
    half = 6 + 10 * top + 1.5 * np.clip((yy - 32) / 32, 0, 1)                 # sides almost straight,
    half += 1.5 * np.clip((yy - 66) / 3, 0, 1)                                # a little lip
    m |= (yy >= 24) & (yy <= 70) & (abs(xx - cx) <= half)
    m |= ((xx - cx) / 6.5) ** 2 + ((yy - 104) / 7) ** 2 <= 1                 # the head,
    m |= (yy >= 104) & (yy <= 136) & (abs(xx - cx) <= 6.5 + 2 * np.clip((yy - 104) / 8, 0, 1))  # long hair down
    body = 10 + 6 * np.clip((yy - 116) / 3, 0, 1) ** 0.5                      # square shoulders,
    body -= 3 * np.clip((yy - 124) / 26, 0, 1)                                # arms hanging to the waist,
    body += 6 * np.clip((yy - 150) / 36, 0, 1) ** 1.5                         # a robe to the ground
    m |= (yy >= 116) & (yy <= 186) & (abs(xx - cx) <= body)
    return m


def glimpse_lines(rows):
    """glimpse_mask as an HDMA table for WH0 / WH1 (window 1), from screen line 0, each line showing the
    picture's row rows[line] (build.photo_row): runs of lines with the same span (left > right: none), each a
    count (1..127), left, right; a 0 ends it."""
    m = glimpse_mask()
    spans = []
    for row in (m[r] for r in rows):
        xs = np.flatnonzero(row)
        if len(xs) and len(xs) != xs[-1] - xs[0] + 1:
            raise FxError('a row of the figure is more than one run')
        spans.append((int(xs[0]), int(xs[-1])) if len(xs) else (255, 0))
    out = bytearray()
    i = 0
    while i < len(spans):
        n = 1
        while i + n < len(spans) and spans[i + n] == spans[i] and n < 127:
            n += 1
        out += bytes([n, *spans[i]])
        i += n
    return bytes(out + b'\0')
