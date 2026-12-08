"""Pad-only tests of 夜鳴き鐘 on the unmodified Snes9x 1.63 libretro core.

The fixture scenario (tests/yonaki/fixture: every op, gated choices, six endings, おまけ after 3 endings) is
built into build/yonaki-test/ first.  Every action reaches the ROM through joypad bits only; checks read WRAM
by label and the battery RAM (carried between power cycles like a frontend's .srm file).
Results: build/yonaki-test/tests.json; screenshots: build/yonaki-test/shots/<test>/; pad traces:
build/yonaki-test/traces/<test>.json.

usage: python3 -I tests/yonaki/run.py [--real] [test ...]
  --real   also build the real scenario (data/yonaki/scenario -> build/yonaki) and play every ending of it
"""
import sys, json, pathlib, traceback, struct, random, time, re
from binascii import crc_hqx
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import buildrom                       # noqa: E402
import routes                         # noqa: E402
from drive import Driver, Stuck, ROOT  # noqa: E402

B = ROOT / 'build/yonaki-test'
results = {}
REAL = '--real' in sys.argv
args = [a for a in sys.argv[1:] if not a.startswith('--')]


def new(name, sram=None, build=B):
    g = Driver(build=build, sram=sram)
    g.name = name
    g.shots = build / 'shots' / name
    return g


def shot(g, label, settle=True):
    if settle:
        for _ in range(120):
            if not (g.w('text_dirty') | g.w('text_dirty', 2) | g.w('photo_dirty')):
                break
            g.run(1)
        g.run(2)
    g.shot(g.shots / f'{label}.png')


def hw(g):
    return dict(frames=g.frame, lag_count=g.w('lag_count'), vblank_overrun_count=g.w('vblank_overrun_count'),
                nmi_end_line_max=g.w('nmi_end_line_max'), dma_bytes_max=g.w('dma_bytes_max'),
                dma_deferred=g.w('dma_deferred'), text_clip=g.w('text_clip'), paragraphs=g.w('paragraphs'))


def view(g, label):
    """A picture for review only, not a capture: bsnes (tests/yonaki/bsnes.py) compares captures at the same frame,
    and from power-on its game runs a frame behind Snes9x's until an input lines them up, which shows on pictures
    that change every frame (the opening's writing)."""
    g.shot(g.shots / f'{label}.png')
    g.captures.pop()


def finish(g, rec):
    h = hw(g)
    rec.update(h)
    assert h['vblank_overrun_count'] == 0, 'NMI work ran past the V-blank'
    assert 225 <= h['nmi_end_line_max'] <= 261 or h['nmi_end_line_max'] == 0, ('NMI end line', h['nmi_end_line_max'])
    assert h['text_clip'] == 0, 'a glyph was clipped'
    assert h['dma_deferred'] == 0, 'a DMA job had to wait'
    sram = g.sram_image()
    g.trace(B / 'traces' / f'{g.name}.json')
    g.close()
    return sram


# ------------------------------------------------------------------ SRAM decoding (tests only)
def words(b, a, n):
    return struct.unpack_from(f'<{n}H', b, a)


def record(sram, k):
    copies = []
    for a in (0x100 * k, 0x400 + 0x100 * k):
        b = sram[a:a + 150]
        if b[:2] == b'YN' and words(b, 2, 2) == (k, 3) and crc_hqx(b[2:148], 0xFFFF) == words(b, 148, 1)[0]:
            copies.append(a)
    if len(copies) == 2:
        delta = (words(sram, copies[1] + 48, 1)[0] - words(sram, copies[0] + 48, 1)[0]) & 0xFFFF
        if 0 < delta < 0x8000:
            return copies[1]
    return copies[0] if copies else None


def patch_record_word(image, a, offset, value):
    struct.pack_into('<H', image, a + offset, value)
    struct.pack_into('<H', image, a + 148, crc_hqx(image[a + 2:a + 148], 0xFFFF))


def global_block(sram):
    a = record(sram, 0)
    if a is None:
        return dict(valid=False, speed=1, endings=0, gflags=0)
    speed, endings, gflags = struct.unpack_from('<HII', sram, a + 10)
    return dict(valid=True, speed=speed, endings=endings, gflags=gflags)


def read_header(sram, build_id):
    return sram[0x800:0x808] == struct.pack('<2sHI', b'YR', 3, build_id)


def slot_block(sram, k):
    a = record(sram, k + 1)
    if a is None:
        return dict(valid=False)
    kind, tid = words(sram, a + 10, 2)
    return dict(valid=True, kind=kind, id=tid)


def is_read(sram, tid):
    i, bit = divmod(tid, 8)
    return bool(sram[0x808 + i] & sram[0xC00 + i] & (1 << bit))


def asm_const(name):
    return int(re.search(rf'^{name}\s*=\s*(\d+)', (ROOT / 'src/yonaki/yonaki.s').read_text(), re.M)[1])


# ------------------------------------------------------------------ tests
def shiori_win():
    """ShioriWin of the build: the light's edges on each bookmark"""
    line = next(l for l in (B / 'data.inc').read_text().splitlines() if l.startswith('ShioriWin:'))
    v = [int(x) for x in line.split('.word')[1].split(';')[0].split(',')]
    return list(zip(v[::2], v[1::2]))


def bookmarks(g):
    """はじめる: the bookmarks screen; -> the three slot_valid"""
    g.menu_to(g.title_items().index(0))
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'SLOTS', 600, 'bookmarks')
    g.run(20)
    return [g.w('slot_valid', 2 * k) for k in range(3)]


def test_boot():
    """Empty battery: both blocks are reset; the title has はじめる / 結末の一覧.  はじめる shows the three bookmarks
    (all empty), the light on the first; → moves it to the next; B goes back to the title."""
    g = new('boot', sram=bytes(8192))
    rec = {}
    g.title()
    rec['title_frame'] = g.frame
    assert g.frame < 400, g.frame
    assert g.w('sram_resets') == 3, g.w('sram_resets')
    assert g.title_items() == [0, 2], g.title_items()
    assert g.w('spc_ready') == 1, 'the sound driver did not answer'
    shot(g, 'title')
    assert bookmarks(g) == [0, 0, 0]
    win = shiori_win()
    assert g.w('spot_on') == 1 and g.w('slot_k') == 0 and (g.w('win_l'), g.w('win_r')) == win[0]
    shot(g, 'bookmarks')
    g.tap('RIGHT', 2, 2)
    g.until(lambda: (g.w('win_l'), g.w('win_r')) == win[1], 60, 'the light on the second bookmark')
    shot(g, 'bookmark2')
    g.tap('B', 2, 2)
    g.title()
    assert g.w('spot_on') == 0
    sram = finish(g, rec)
    gb = global_block(sram)
    assert gb['valid'] and gb['endings'] == 0 and gb['speed'] == 1, gb
    assert read_header(sram, g.layout['build_id'])
    return rec


def test_corrupt():
    """Random battery contents: everything is reset, nothing crashes, no bookmark is offered."""
    rnd = random.Random(7)
    g = new('corrupt', sram=bytes(rnd.randrange(256) for _ in range(8192)))
    rec = {}
    g.title()
    assert g.w('sram_resets') == 3, g.w('sram_resets')
    assert bookmarks(g) == [0, 0, 0]
    sram = finish(g, rec)
    assert global_block(sram)['valid'] and read_header(sram, g.layout['build_id'])
    assert not any(sram[0x808:0xC00]) and not any(sram[0xC00:0xFF8])
    return rec


def test_opening():
    """At power-on the opening plays by itself: the title written on black in its stroke order (the first part of
    its palette animation); the white with the figure under the bell left black in it (@fx glimpse, window 1); ink
    running down from the title (the second part) as it goes dark red (@fx stain); back into black (@fx out), a
    picture, and the title out of the white, which stays up while the menu comes; a button skips it to the title.
    It keeps nothing in the battery."""
    rec = {}
    g = new('opening', sram=bytes(8192))
    pics = g.layout['pictures']
    title = pics.index('@title')
    g.until(g.opening, 400, 'the opening')

    def ink():          # the title's pale lettering
        s = g.screen()[16:208].astype(int)
        return int(((s[..., 0] > 190) & (s[..., 1] > 180)).sum())
    g.until(lambda: g.w('pic_cur') == pics.index('title_ink') and g.w('anim_left'), 400, 'the title written')
    rec['ink_start'] = ink()
    g.until(lambda: not g.w('anim_left'), 240, 'the writing')
    g.run(2)
    rec['ink_written'] = ink()
    assert rec['ink_written'] > rec['ink_start'] + 500, rec
    view(g, 'title_ink')
    g.until(lambda: g.w('glimpse_on'), 300, 'the figure in the white')
    g.run(1)
    s = g.screen()[16:208].astype(int)
    rec['glimpse_white'] = round(float((s.min(2) > 200).mean()), 3)
    rec['glimpse_figure_rows'] = int((s[:, 120].max(1) < 40).sum())      # the bell and the figure, black
    assert rec['glimpse_white'] > 0.8 and rec['glimpse_figure_rows'] > 100, rec
    view(g, 'glimpse')
    g.until(lambda: g.w('anim_part') == 2 and not g.w('anim_left') and g.w('stain_cur') == 16, 300, 'the ink run')
    g.run(2)
    s = g.screen()[16:208].astype(int)
    rec['red_ink'] = int(((s[..., 0] > 60) & (s[..., 0] > 3 * s[..., 1])).sum())
    rec['drips'] = int((s[170:, 180:240].max(2) > 40).sum())           # below the lowest character
    assert rec['red_ink'] > 500 and rec['drips'] > 20 and ink() < rec['ink_written'] // 10, rec
    view(g, 'title_ink_run')
    g.until(lambda: g.w('blanked'), 200, 'back into black')
    g.until(lambda: g.w('pic_cur') == pics.index('valley') and not g.w('blanked'), 400, 'first shot')
    g.until(lambda: g.w('pic_cur') == title, 600, 'the title picture')
    blanks = []
    g.observers.append(lambda game: blanks.append(game.w('blanked')))
    g.until(lambda: g.state() == 'TITLE', 600, 'the title menu')
    assert not any(blanks), 'the title picture went dark before the menu'
    rec['title_frame'] = g.frame
    sram = finish(g, rec)
    assert not any(sram[0x808:0xC00]) and global_block(sram)['gflags'] == 0, 'the opening kept something'
    g = new('opening_skip', sram=bytes(8192))
    g.until(lambda: g.opening() and not g.w('blanked'), 600, 'the opening')
    start = g.frame
    g.tap('B', 2, 2)
    g.until(lambda: g.state() == 'TITLE' and g.w('bright') == 15, 300, 'skipped to the title')
    rec['skip_frames'] = g.frame - start
    finish(g, rec.setdefault('skip', {}))
    return rec


def test_demo():
    """Left on the title, the story plays itself from *demo, the next time from *demo2, then *demo again: it reads
    and chooses with no button pressed, keeps no read mark, flag or ending, and a button (or the end of its time)
    brings the title back."""
    idle, frames = asm_const('DEMO_IDLE'), asm_const('DEMO_FRAMES')
    g = new('demo', sram=bytes(8192))
    rec = {}
    g.title()
    start = g.frame
    g.until(lambda: g.w('demo_on'), idle + 60, 'demo')
    rec['idle_frames'] = g.frame - start
    assert g.w('demo_next') == 1, 'the next demo is *demo2'
    assert rec['idle_frames'] >= idle - 10, rec
    g.until(lambda: g.state() == 'CHOICE', 4000, 'a choice in the demo')
    p = g.w('paragraphs')
    g.until(lambda: g.state() != 'CHOICE', 400, 'the demo chooses')
    g.until(lambda: g.w('paragraphs') > p and g.state() == 'WAIT', 3000, 'the demo reads on')
    shot(g, 'demo')
    g.tap('B', 2, 2)
    g.until(lambda: g.state() == 'TITLE' and not g.w('demo_on'), 1500, 'a button: back to the title')
    g.until(lambda: g.w('demo_on'), idle + 400, 'the second demo')
    assert g.w('demo_next') == 0, 'after *demo2, *demo again'
    g.until(lambda: g.state() == 'WAIT', 1500, 'the second demo reads')
    shot(g, 'demo2')
    g.until(lambda: g.state() == 'TITLE' and not g.w('demo_on'), frames + 1500, 'the demo ends by itself')
    sram = finish(g, rec)
    assert not any(sram[0x808:0xC00]) and not any(sram[0xC00:0xFF8]), 'the demo marked text as read'
    assert not any(slot_block(sram, k)['valid'] for k in range(3)), 'the demo wrote a bookmark'
    gb = global_block(sram)
    assert gb['endings'] == 0 and gb['gflags'] == 0, gb
    return rec


ROUND = {}


def test_endings():
    """Every ending of the fixture in the order of tests/yonaki/routes.py, the battery carried between power
    cycles: the ending is recorded in SRAM, its global flag set (cleared_main only by the true ending), the
    gated option appears only after the unlock, おまけ appears after 3 endings."""
    lay = json.loads((B / 'layout.json').read_text())
    order, missing = routes.plan(lay)
    assert not missing, missing
    eidx = {e['id']: i for i, e in enumerate(lay['endings'])}
    gidx = {n: i for i, n in enumerate(lay['gflags'])}
    sram = bytes(8192)
    rec = dict(order=[])
    gated_seen = {}
    for n in order:
        g = new(f'ending_{n["ending"]}', sram=sram)
        g.title()
        items = g.title_items()
        seen = global_block(sram)['endings']
        assert (3 in items) == (bin(seen).count('1') >= 3), (items, seen)
        g.title_pick(3 if n['start'] == 'omake' else 0)
        if n['start'] == 'start':
            st = g.advance()
            assert st == 'CHOICE'
            texts = [o['text'] for _, _, o in g.options()]
            gated_seen[n['ending']] = '古い写真のことを聞く' in texts
            unlocked = bool(global_block(sram)['gflags'] >> gidx['cleared_main'] & 1)
            assert gated_seen[n['ending']] == unlocked, (texts, unlocked)
        g.play(n['path'])
        assert g.w('endings_reached') == eidx[n['ending']] + 1
        g.run(240)
        shot(g, 'ending')
        g.ending_to_title()
        r = {}
        sram = finish(g, r)
        gb = global_block(sram)
        assert gb['valid']
        assert gb['endings'] >> eidx[n['ending']] & 1, 'ending not recorded'
        for f in lay['endings'][eidx[n['ending']]]['sets']:
            assert gb['gflags'] >> gidx[f] & 1, f'{f} not set'
        if n['ending'] in ('F02', 'F03'):
            assert not gb['gflags'] >> gidx['cleared_main'] & 1 or 'F01' in rec['order'], 'cleared_main too early'
        rec['order'].append(n['ending'])
        rec[n['ending']] = dict(choices=len(n['path']), **r)
    assert global_block(sram)['endings'] == (1 << len(lay['endings'])) - 1
    rec['gated_option_visible'] = gated_seen
    ROUND['sram'] = sram
    return rec


def test_endings_list():
    """結末の一覧: n/N and the seen titles; B back to the title."""
    sram = ROUND.get('sram')
    rec = {}
    for name, img in (('list_empty', bytes(8192)), ('list_full', sram)):
        if img is None:
            continue
        g = new(name, sram=img)
        g.title()
        g.title_pick(2)
        g.until(lambda: g.state() == 'ENDLIST', 200, 'endings list')
        shot(g, 'list')
        g.tap('B', 2, 4)
        g.title()
        rec[name] = {}
        finish(g, rec[name])
    return rec


def checkpoint(g):
    fields = ('pic_cur', 'music_cur', 'amb_cur', 'chapter_cur', 'dark_on', 'ripple_on')
    silhouettes = [
        tuple(g.w(field, i) for field in ('sil_key', 'sil_id', 'sil_x', 'sil_col'))
        for i in range(0, 8, 2) if g.w('sil_key', i) != 0xFFFF
    ]
    return [g.w(field) for field in fields], silhouettes, g.b('lflags', 64), g.b('names', 20)


def test_save_load():
    """The bookmark the play was started in follows the reading (each paragraph and choice is written to it): one
    play is left at a paragraph (slot 1 here: 朱), another at a choice (萌黄, slot 2), タイトルへ; after a power cycle
    はじめる shows them in use and つづきから resumes at the same paragraph / choice; はじめから on one in use
    starts a new play that the bookmark follows from its first paragraph."""
    rec = {}
    g = new('save', sram=bytes(8192))
    g.new_game(slot=1)
    # stop at a paragraph with three silhouettes
    g.until(lambda: g.state() == 'WAIT', 2000, 'first wait')
    while g.w('cur_text') < 3:
        g.tap('A', 1, 2)
        g.until(lambda: g.state() in ('WAIT', 'CHOICE'), 2000, 'wait')
    tid = g.w('cur_text')
    text_checkpoint = checkpoint(g)
    assert len(text_checkpoint[1]) == 3
    shot(g, 'wait')
    assert g.w('save_ok') == 1 and g.w('saves_done') == tid + 1, g.w('saves_done')
    g.press('START', 'MENU')
    shot(g, 'menu')
    g.press('B', 'WAIT')
    g.to_title()
    sram = finish(g, rec.setdefault('first', {}))
    # another play in slot 2: bookmark the first choice
    g = new('save_choice', sram=sram)
    g.new_game(slot=2)
    st = g.advance()
    assert st == 'CHOICE'
    cid = g.w('choice_id')
    choice_checkpoint = checkpoint(g)
    choice_options = g.options()
    choice_text = g.w('last_text')
    shot(g, 'choice')
    assert g.w('save_ok') == 1
    g.press('START', 'MENU')
    g.menu_to(1)
    g.press('A', 'CONFIRM')
    shot(g, 'confirm')
    g.menu_to(0)
    g.tap('A', 2, 4)
    g.title()
    sram = finish(g, rec.setdefault('second', {}))
    s1, s2 = slot_block(sram, 1), slot_block(sram, 2)
    assert s1['valid'] and s1['kind'] == 1 and s1['id'] == tid, s1
    assert s2['valid'] and s2['kind'] == 2 and s2['id'] == cid, s2
    assert not slot_block(sram, 0)['valid']
    # power cycle: the bookmarks in use; slot 1 -> the same paragraph
    g = new('load_text', sram=sram)
    g.title()
    assert bookmarks(g) == [0, 1, 1]
    shot(g, 'slots_load')
    g.tap('B', 2, 4)
    g.title()
    g.title_pick(0, slot=1, fresh=False)
    g.until(lambda: g.state() == 'WAIT', 1200, 'resumed paragraph')
    assert g.w('cur_text') == tid, (g.w('cur_text'), tid)
    assert g.w('loads_done') == 1 and g.w('cur_slot') == 1
    assert checkpoint(g) == text_checkpoint
    shot(g, 'loaded_text')
    finish(g, rec.setdefault('load_text', {}))
    # slot 2 -> the same choice, the paragraph before it redrawn
    g = new('load_choice', sram=sram)
    g.title()
    g.title_pick(0, slot=2, fresh=False)
    g.until(lambda: g.state() == 'CHOICE', 1200, 'resumed choice')
    assert g.w('choice_id') == cid
    assert choice_text != 0xFFFF and g.w('last_text') == choice_text
    assert checkpoint(g) == choice_checkpoint and g.options() == choice_options
    shot(g, 'loaded_choice')
    g.choose(index=0)
    assert g.advance() in ('CHOICE', 'ENDING')
    finish(g, rec.setdefault('load_choice', {}))
    # はじめから on a bookmark in use: the register, then a new play that the bookmark follows
    g = new('restart', sram=sram)
    g.title()
    g.title_pick(0, slot=1, fresh=True)       # (title_pick confirms the register: a new game in slot 1)
    g.until(lambda: g.state() == 'WAIT', 2000, 'new game')
    assert g.w('cur_slot') == 1 and g.w('loads_done') == 0
    first = g.w('cur_text')
    after = finish(g, rec.setdefault('restart', {}))
    s1 = slot_block(after, 1)
    assert s1['valid'] and s1['kind'] == 1 and s1['id'] == first != tid, s1
    assert slot_block(after, 2) == slot_block(sram, 2), 'another bookmark changed'

    # Exercise a choice whose preceding paragraph spans multiple pages, with the music stopped.
    long_text = next(int(k) for k, t in g.layout['texts'].items() if len(t['pages']) > 1)
    silent = bytearray(sram)
    a = record(sram, 3)
    patch_record_word(silent, a, 14, long_text)
    patch_record_word(silent, a, 18, 0xFFFF)
    g = new('load_choice_multipage', sram=silent)
    g.title()
    assert g.w('music_cur') != 0xFFFF
    g.title_pick(0, slot=2, fresh=False)
    g.until(lambda: g.state() == 'CHOICE', 1200, 'resumed choice')
    assert g.w('choice_id') == cid and g.w('last_text') == long_text and g.w('music_cur') == 0xFFFF
    shot(g, 'loaded_choice')
    finish(g, rec.setdefault('load_choice_multipage', {}))
    rec['text_id'] = tid
    rec['choice_id'] = cid
    return rec


def test_recovery():
    """Boot from images cut during actual overwrites and from selectively damaged copies."""
    rec = {}
    g = new('recovery_source', sram=bytes(8192))
    g.new_game()
    g.until(lambda: g.state() == 'WAIT', 2000, 'first wait')

    def save():                         # (the bookmark follows the reading)
        assert g.w('save_ok') == 1

    def next_text():
        old = g.w('cur_text')
        g.tap('A', 3, 2)                # (a press of a frame may fall in the bookmark's write as the wait begins)
        g.until(lambda: g.state() == 'WAIT' and g.w('cur_text') != old, 2000, 'next paragraph')
        return g.w('cur_text')

    def next_speed(speed):
        g.press('START', 'MENU')
        g.menu_to(0)
        g.tap('A', 2, 2)
        g.until(lambda: g.state() == 'MENU' and g.w('speed') == speed, 300, 'next speed')
        g.press('B', 'WAIT')

    save()
    previous_text = next_text()
    save()
    # the same paragraph in the second bookmark: a new game in it, read up to there
    g.to_title()
    g.title_pick(0, slot=1)
    for _ in range(200):
        g.until(lambda: g.state() == 'WAIT', 2000, 'paragraph')
        if g.w('cur_text') == previous_text:
            break
        g.tap('A', 1, 2)
    assert g.w('cur_text') == previous_text
    save()
    # the first bookmark again: つづきから
    g.to_title()
    g.title_pick(0, slot=0, fresh=False)
    g.until(lambda: g.state() == 'WAIT' and g.w('cur_text') == previous_text, 2000, 'resumed')
    mid_text = next_text()              # (previous_text read)
    next_speed(2)
    before = g.sram_image()
    latest_text = next_text()           # one write of the bookmark
    save()
    next_speed(3)
    after = finish(g, rec.setdefault('source', {}))
    old_global, old_slot = (record(before, k) for k in (0, 1))
    new_global, new_slot = (record(after, k) for k in (0, 1))
    assert (new_global, new_slot) == (old_global ^ 0x400, old_slot ^ 0x400)
    assert all(before[a:a + 2] == b'YN' for a in (new_global, new_slot)), 'overwrite must reuse occupied copies'
    assert is_read(before, previous_text)

    def check(name, battery, speed, tid, slot=0, resets=0):
        g = new(f'recovery_{name}', sram=battery)
        g.title()
        assert g.w('speed') == speed and g.w('sram_resets') == resets
        assert is_read(g.sram_image(), previous_text)
        assert bookmarks(g)[:2] == [int(slot == 0), 1]
        g.tap('B', 2, 4)
        g.title()
        g.title_pick(0, slot=slot, fresh=False)
        g.until(lambda: g.state() == 'WAIT', 1200, 'resumed')
        assert g.w('loads_done') == 1 and g.w('cur_text') == tid
        shot(g, 'resumed')
        finish(g, rec.setdefault(name, {}))

    for name, end in (('invalidated', 1), ('mid_write', 23), ('before_commit', 150)):
        torn = bytearray(before)
        for a in (new_global, new_slot):
            torn[a] = 0                   # marker invalidated before any payload writes
            torn[a + 1:a + end] = after[a + 1:a + end]
        check(name, torn, 2, mid_text)
    check('committed', after, 3, latest_text)

    damaged = bytearray(after)
    damaged[new_global + 10] ^= 1         # plausible speed and paragraph, invalid CRC
    damaged[new_slot + 12] ^= 1
    check('bad_crc', damaged, 2, mid_text)

    malformed = bytearray(after)
    patch_record_word(malformed, new_global, 10, 4)
    patch_record_word(malformed, new_slot, 26, 0xFFFE)
    check('bad_range', malformed, 2, mid_text)

    for a in (old_global, old_slot):
        damaged[a] = 0
    check('both_invalid', damaged, 1, previous_text, slot=1, resets=1)

    wrapped = bytearray(after)
    for old, new_copy in ((old_global, new_global), (old_slot, new_slot)):
        patch_record_word(wrapped, old, 48, 0xFFFF)
        patch_record_word(wrapped, new_copy, 48, 0)
    check('wrapped', wrapped, 3, latest_text)
    return rec


def test_chapters():
    """As in SFC Kamaitachi no Yoru: once a play of a bookmark has reached an ending, its card counts the endings
    its plays reached (1回) and it offers 各章のはじめから and no つづきから; it lists the chapters its plays reached, and one chosen starts again from its
    label with the local flags and names the play reached it with.  That play goes on in the bookmark (つづきから
    again once it has a paragraph)."""
    rec = {}
    lay = json.loads((B / 'layout.json').read_text())
    ch1 = lay['chapters'].index('第一章　玄関')
    nbytes = (len(lay['lflags']) + 7) // 8
    route = next(n for n in routes.plan(lay)[0] if n['start'] == 'start' and not n['gflags']
                 and n['path'][0][2] == 'm_inn')
    g = new('chapters', sram=bytes(8192))
    g.title()
    g.title_pick(0, slot=0)
    assert g.advance() == 'CHOICE'
    g.choose(target='m_inn')                  # talked_inn, kept with 第一章
    for _ in range(20):                       # read on to 第一章
        g.until(lambda: g.state() == 'WAIT', 3000, 'paragraph')
        if g.w('chapter_cur') == ch1:
            break
        g.tap('A', 3, 2)
    assert g.w('chapter_cur') == ch1
    first = g.w('cur_text')
    flags = g.b('lflags', nbytes)
    assert any(flags)
    g.play(route['path'][1:])
    g.ending_to_title()
    sram = finish(g, rec.setdefault('ended', {}))
    assert slot_block(sram, 0)['kind'] == 3, slot_block(sram, 0)
    a = record(sram, 16)
    done, mask = words(sram, a + 10, 2)
    assert done == 1 and mask == 1 | 1 << ch1, (done, mask)
    # the bookmark: 各章のはじめから / はじめから; the chapters reached; 第一章 with its flags
    g = new('chapters_start', sram=sram)
    g.title()
    g.menu_to(g.title_items().index(0))
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'SLOTS', 600, 'bookmarks')
    g.run(20)
    shot(g, 'card')                           # 藍のしおり 1回 (the endings its plays reached)
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'RESUME', 600, 'options')
    g.run(4)
    assert g.title_items() == [1, 2], g.title_items()
    shot(g, 'options')
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'CHAPTERS', 600, 'chapters')
    g.run(4)
    assert g.title_items() == [0, ch1], g.title_items()
    shot(g, 'chapters')
    g.tap('B', 2, 4)
    g.until(lambda: g.state() == 'RESUME', 600, 'B: the options again')
    g.run(4)
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'CHAPTERS', 600, 'chapters')
    g.menu_to(1)
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'WAIT', 3000, '第一章 again')
    assert g.w('cur_text') == first and g.w('cur_slot') == 0 and g.w('chapter_cur') == ch1
    assert g.b('lflags', nbytes) == flags
    shot(g, 'started')
    g.to_title()
    sram = finish(g, rec.setdefault('started', {}))
    assert slot_block(sram, 0)['kind'] == 1 and slot_block(sram, 0)['id'] == first
    g = new('chapters_resume', sram=sram)
    g.title()
    g.menu_to(g.title_items().index(0))
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'SLOTS', 600, 'bookmarks')
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'RESUME', 600, 'options')
    g.run(4)
    assert g.title_items() == [0, 1, 2], g.title_items()
    shot(g, 'options_again')
    finish(g, rec.setdefault('resume', {}))
    return rec


def test_names():
    """A new game shows the names in the guest register; 名前を書きなおす asks for the two names: B deletes, the
    pages and the cursor type new ones, START decides; the names are kept in the battery RAM and drawn in the story
    in place of 航 / 千尋 (結城 and 早瀬 are fixed).  B on an empty first name cancels: the register again with the
    names as they were; START there decides (このまま始める), B goes back to the bookmarks."""
    rec = {}
    lay = json.loads((B / 'layout.json').read_text())
    gi = {c: i for i, c in enumerate(lay['glyphs'])}
    g = new('names', sram=bytes(8192))
    g.title()
    g.to_register()
    shot(g, 'register')
    g.tap('B', 2, 4)
    g.until(lambda: g.state() == 'SLOTS', 600, 'B: the bookmarks')
    g.tap('A', 2, 4)
    g.until(lambda: g.state() == 'WELCOME', 600, 'guest register')
    g.rename()
    assert g.name_glyphs(0) == [gi['航']] and g.name_glyphs(1) == [gi['千'], gi['尋']], 'default names'
    shot(g, 'entry')
    g.tap('B', 2, 6)
    assert g.name_glyphs(0) == []
    for _ in range(2):                        # to the first kanji page: 結城千尋早瀬佐藤...
        g.tap('R', 2, 0)
        g.until(lambda: g.state() == 'NAME', 600, 'page')
    assert g.w('ne_page') == 2
    g.name_pick(0, 6)
    g.name_pick(0, 7)
    assert g.name_glyphs(0) == [gi['佐'], gi['藤']], g.name_glyphs(0)
    g.tap('START', 2, 6)
    assert g.w('ne_field') == 1
    g.tap('B', 2, 6)
    g.tap('B', 2, 6)
    g.name_pick(8, 0)                         # かな
    g.until(lambda: g.state() == 'NAME', 600, 'page')
    g.name_pick(3, 0)                         # ま
    g.name_pick(4, 1)                         # り
    assert g.name_glyphs(1) == [gi['ま'], gi['り']], g.name_glyphs(1)
    shot(g, 'typed')
    g.tap('START', 2, 6)
    g.until(lambda: g.state() in ('WAIT', 'TYPE'), 2000, 'story')
    for _ in range(3):                        # the bus: 早瀬千尋さんは…
        g.until(lambda: g.state() == 'WAIT', 2000, 'wait')
        g.tap('A', 1, 2)
    g.until(lambda: g.state() == 'WAIT', 2000, 'wait')
    shot(g, 'story')
    g.press('START', 'MENU')
    g.menu_to(1)
    g.press('A', 'CONFIRM')
    g.menu_to(0)
    g.tap('A', 2, 4)
    g.title()
    sram = finish(g, rec.setdefault('typed', {}))
    a = record(sram, 0) + 20
    assert words(sram, a, 3) == (2, gi['佐'], gi['藤'])
    assert words(sram, a + 10, 3) == (2, gi['ま'], gi['り'])
    g = new('names2', sram=sram)              # kept after a power cycle
    g.title()
    g.to_register()
    g.rename()
    assert g.name_glyphs(0) == [gi['佐'], gi['藤']] and g.name_glyphs(1) == [gi['ま'], gi['り']]
    g.tap('B', 2, 6)
    g.tap('B', 2, 6)
    assert g.name_glyphs(0) == []
    g.tap('B', 2, 6)                          # empty first name: back to the register, the names kept
    g.until(lambda: g.state() == 'WELCOME', 600, 'the register again')
    assert g.name_glyphs(0) == [gi['佐'], gi['藤']] and g.name_glyphs(1) == [gi['ま'], gi['り']]
    shot(g, 'register_again')
    g.tap('START', 2, 4)                      # START: このまま始める
    g.until(lambda: g.state() in ('TYPE', 'WAIT'), 2000, 'START starts the story')
    finish(g, rec.setdefault('kept', {}))
    return rec


def test_name_layout():
    """A line with a name is laid out for the name's length: 千尋さんは、黙って窓の外を見ていた。 is one line with
    the default heroine's name (2 characters) and two with one of 4 (the ROM keeps the breaks of every length)."""
    rec = {}

    def lines(g):
        tid = next(int(k) for k, t in g.layout['texts'].items()
                   if ''.join(ln for page in t['pages'] for ln in page) == '\x04さんは、黙って窓の外を見ていた。')
        before = 0
        for _ in range(20):
            g.until(lambda: g.state() == 'WAIT', 3000, 'paragraph')
            if g.w('cur_text') == tid:
                return (g.w('page_line') - before) // asm_const('LINE_PX')
            before = g.w('page_line')
            g.tap('A', 1, 3)
        raise AssertionError('the paragraph with the name was not shown')

    g = new('name_layout', sram=bytes(8192))
    g.new_game()
    rec['default_lines'] = lines(g)
    finish(g, rec.setdefault('default', {}))
    g = new('name_layout4', sram=bytes(8192))
    g.title()
    g.to_register()
    g.rename()
    g.tap('START', 2, 6)                      # the hero's name stays 航
    g.tap('B', 2, 6)
    g.tap('B', 2, 6)
    for row, col in ((3, 0), (4, 1), (3, 0), (4, 1)):   # まりまり
        g.name_pick(row, col)
    assert len(g.name_glyphs(1)) == 4, g.name_glyphs(1)
    g.tap('START', 2, 6)
    rec['long_lines'] = lines(g)
    finish(g, rec.setdefault('long', {}))
    assert (rec['default_lines'], rec['long_lines']) == (1, 2), rec
    return rec


def test_choices():
    """At a choice the options come one after another, OPT_DELAY frames apart (the first in the fixture: two of
    them, the second on two lines).  Choosing an inline option begins a new page, with the option chosen as its
    first sentence typed like any paragraph, a glyph a frame, and waited on (the text above it and the options
    go)."""
    rec = {}
    lay = json.loads((B / 'layout.json').read_text())
    src = {f: (ROOT / 'tests/yonaki/fixture/scenario' / f).read_text().splitlines()
           for f in {c['where'].split(':')[0] for c in lay['choices'].values()}}
    inline = {int(cid) for cid, c in lay['choices'].items()
              if src[c['where'].split(':')[0]][int(c['where'].split(':')[1]) - 1].split() == ['@choice', 'inline']}
    top, delay = asm_const('TY0') + asm_const('STORY_TOP'), asm_const('OPT_DELAY')
    gw, gh = asm_const('GLYPH_W'), asm_const('GLYPH_H')
    x = asm_const('TX0') + gw                                          # the option letters (bitmap x)
    bmp = 0x2000                                                       # BMP ($7E2000), 480 bytes a tile row

    def letter(game, px, x0=x, x1=x + gw):                             # ink in the bitmap: an option letter
        y = top + px
        return sum(any(game.wram(bmp + (r >> 3) * 480 + c * 16 + (r & 7) * 2, 2))
                   for r in range(y, y + gh) for c in range(x0 >> 3, (x1 >> 3) + 1))

    def line(game, px):                                                # ink across a story line
        return letter(game, px, 0, 239)
    g = new('choices', sram=bytes(8192))
    g.new_game()
    marks = []
    grid = range((32 - top) & 7, 192 - gh - top, 8)                    # where an option line may start (OPT_PHASE)
    g.observers.append(lambda game: marks.append((game.frame, {r: letter(game, r) for r in grid})))
    assert g.advance() == 'CHOICE'
    g.observers.pop()
    rows = [g.w('opt_line', 2 * i) for i in range(g.w('opt_count'))]
    # the frame each option's letter is drawn: after the last frame its place on the page was empty
    seen = [next(f for f, ink in reversed(marks) if not ink[r]) + 1 for r in rows]
    rec['option_frames'] = [b - a for a, b in zip(seen, seen[1:])]
    assert len(rows) >= 2 and all(d >= delay for d in rec['option_frames']), rec
    shot(g, 'options')
    # an inline choice: the route of an ending through it
    order, _ = routes.plan(lay)
    path = next(n['path'] for n in order if n['start'] == 'start' and any(c in inline for c, *_ in n['path']))
    g = new('choices_inline', sram=bytes(8192))
    g.new_game()
    for cid, k, lab, text in path:
        st = g.advance()
        if isinstance(cid, str):                                       # a name typed (@ask)
            assert st == 'NAME', st
            g.type_answer(text)
            continue
        assert st == 'CHOICE', st
        if cid in inline:
            rec['before'] = g.w('page_line')
            lines, inks = [], []
            g.observers.append(lambda game: (lines.append(game.w('page_line')), inks.append(line(game, 0))))
            g.choose(index=k)
            g.until(lambda: g.state() == 'WAIT', 2000, 'the text after the choice')
            g.observers.pop()
            rec['page_lines_after'] = sorted(set(lines))
            assert rec['before'] > 0 and 0 in lines, rec
            tid, echo = next((int(k), t) for k, t in g.layout['texts'].items()
                             if ''.join(ln for page in t['pages'] for ln in page) == text)
            rec['echo_lines'] = len(echo['pages'][0])
            # it opens the page and the game waits on it
            assert g.w('cur_text') == tid and g.w('page_line') == asm_const('LINE_PX') * rec['echo_lines'] and letter(g, 0), rec
            # typed: from the page clear (the first glyph comes in the same frame) its first line grows about a
            # glyph a frame until it is whole
            cleared = next(i for i in range(1, len(inks)) if inks[i] < inks[i - 1]) - 1
            full = inks.index(inks[-1], cleared + 1)
            rec['echo_typing_frames'] = full - cleared
            assert rec['echo_typing_frames'] >= len(echo['pages'][0][0]) - 1, rec
            shot(g, 'inline_chosen')
            break
        g.choose(index=k)
    finish(g, rec)
    return rec


def test_fastforward():
    """B held skips read paragraphs only: it stops at the first unread one and waits there."""
    rec = {}
    g = new('ff', sram=bytes(8192))
    g.new_game()
    g.until(lambda: g.state() == 'WAIT', 2000, 'first wait')
    while g.w('cur_text') < 7:
        g.tap('A', 1, 2)
        g.until(lambda: g.state() in ('WAIT', 'CHOICE'), 2000, 'wait')
    last = g.w('cur_text')         # waiting on it: not read yet
    g.press('START', 'MENU')
    g.menu_to(1)
    g.press('A', 'CONFIRM')
    g.menu_to(0)
    g.tap('A', 2, 4)
    g.title()
    sram = finish(g, rec.setdefault('read', {}))
    assert is_read(sram, last - 1) and not is_read(sram, last), 'read marks'
    interrupted = bytearray(sram)
    interrupted[0x808 + (last >> 3)] |= 1 << (last & 7)  # power lost before the mirror byte
    g = new('ff2', sram=interrupted)
    g.new_game()
    t0 = g.frame
    g.until(lambda: g.state() in ('TYPE', 'WAIT'), 2000, 'first text')
    for _ in range(3000):
        g.run(1, ('B',))
        if g.state() == 'WAIT' and g.w('cur_text') == last and g.w('cur_read') == 0:
            break
    assert g.w('cur_text') == last, (g.w('cur_text'), last)
    rec['frames_to_unread'] = g.frame - t0
    g.run(90, ('B',))
    assert g.state() == 'WAIT' and g.w('cur_text') == last, 'B went past unread text'
    shot(g, 'stopped_at_unread')
    finish(g, rec.setdefault('skip', {}))
    return rec


def test_speed():
    """文字の速さ cycles 遅い→普通→速い→瞬間 and is kept in the battery."""
    rec = {}
    g = new('speed', sram=bytes(8192))
    g.new_game()
    g.until(lambda: g.state() == 'WAIT', 2000, 'first wait')
    g.press('START', 'MENU')
    g.menu_to(0)
    speeds = [g.w('speed')]
    for _ in range(3):
        g.tap('A', 2, 2)
        g.until(lambda: g.state() == 'MENU' and g.w('speed') != speeds[-1], 300, 'speed')
        g.run(30)
        speeds.append(g.w('speed'))
    shot(g, 'menu_speed')
    assert speeds == [1, 2, 3, 0], speeds
    g.press('B', 'WAIT')
    # slow: a glyph every other frame
    g.tap('A', 1, 1)
    sram = finish(g, rec)
    assert global_block(sram)['speed'] == 0
    g = new('speed2', sram=sram)
    g.title()
    assert g.w('speed') == 0
    finish(g, {})
    rec['speeds'] = speeds
    return rec


def test_effects():
    """The route through every effect of the fixture with screenshots of the moments (dim, silhouettes,
    ripple, dark, mosaic, flash); the colour math and HDMA states are read from the shadows."""
    rec = {}
    g = new('effects', sram=bytes(8192))
    g.new_game()
    seen = {}
    for _ in range(40000):
        st = g.state()
        if st in ('CHOICE', 'ENDING'):
            if st == 'CHOICE':
                shot(g, f'choice_{g.w("choice_id")}')
                opts = g.options()
                g.choose(index=0)
                if g.w('choice_id') == 2:
                    break
                continue
            break
        if st == 'WAIT':
            t = g.w('cur_text')
            if t not in seen:
                seen[t] = dict(cgadsub=g.w('reg_cgadsub'), hdma=g.w('reg_hdma'), dim=g.w('dim_cur'),
                               sils=sum(1 for k in range(4) if g.w('sil_key', 2 * k) != 0xFFFF),
                               dark=g.w('dark_on'), pic=g.w('pic_cur'), line=g.w('page_line'))
                shot(g, f'text_{t:03d}')
            g.tap('A', 1, 1)
        elif st == 'TYPE':
            g.tap('A', 1, 1)
        else:
            if g.w('reg_mosaic') & 0xF0 and 'mosaic' not in rec:
                rec['mosaic'] = g.frame
                g.shot(g.shots / 'mosaic.png')
            if g.w('add_level') > 20 and 'flash' not in rec:
                rec['flash'] = g.frame
                g.shot(g.shots / 'flash.png')
            g.run(1)
    rec['texts'] = seen
    by_text = {''.join(p for page in t['pages'] for p in page): int(k) for k, t in g.layout['texts'].items()}
    pics = g.layout['pictures']
    cut, kept = seen[by_text['カメラが切り替わる。']], seen[by_text['文字は残ったまま、玄関が映った。']]
    assert kept['pic'] == pics.index('genkan') and kept['line'] > cut['line'], '@bg keep cleared the text'
    assert kept['sils'] == 1 and kept['dim'] < 31
    lit = seen[by_text['新しい場面では、暗さが晴れている。']]
    assert lit['pic'] == pics.index('lobby') and not lit['dark'] and lit['dim'] < 31, '@bg kept the darkness'
    assert any(v['hdma'] for v in seen.values()), 'ripple never on'
    assert any(v['dim'] == 31 for v in seen.values()), 'dark never reached'
    assert any(v['sils'] == 3 for v in seen.values()), 'three silhouettes never shown together'
    assert 'mosaic' in rec and 'flash' in rec
    finish(g, rec)
    return rec



def test_scheduler():
    """Exercise frame events using actual bytecode and pad input, reading WRAM without modifying it."""
    build = B / 'scheduler'
    buildrom.build(build, buildrom.FIXTURE / 'scheduler/scenario', ['--strict', '--unknown-sound-error'])
    g = new('scheduler', sram=bytes(8192), build=build)
    rec = {}

    def jobs():
        return [(g.w('jobs', i), g.w('jobs', i + 2) & 0xFF, g.w('jobs', i + 6))
                for i in range(g.w('job_head'), g.w('job_tail'), 8)]

    g.new_game()
    g.until(lambda: g.state() == 'WAIT')
    g.run(2)
    sent = g.w('snd_sent')
    commands = [0x40 + g.layout['songs']['journey'], g.layout['sfx']['bell'], 0x70]  # rain = ambience 0
    for i, command in enumerate(commands):
        g.run(1, ('A',) if i == 0 else ())
        assert (g.w('snd_sent'), g.w('snd_last'), g.w('snd_count')) == (sent + i + 1, command, 2 * (2 - i))
        assert g.w('reg_hdma') == 1 and g.w('add_level') == 3 * i
        queued = jobs()
        # text rows, and the UI colours as the photo dims under the first text (the silhouette compensation)
        rows = [job for job in queued if job[1] == 0]
        assert rows and all(dest >= 0x6020 and length == 480 for dest, _, length in rows), queued
        assert all(job[1] == 1 and job[0] == 0 and job[2] <= 32 for job in queued if job[1] != 0), queued
        assert [job[0] for job in rows] == sorted({job[0] for job in rows})
        shot(g, f'requests_{i}', settle=False)
    g.run(1)
    assert g.w('snd_sent') == sent + len(commands), 'a command was repeated'
    rec['spc_commands'] = commands

    # The full-white transition schedules the base palette, its tint override and the first
    # photo row together. Remaining rows proceed top to bottom before the flash can decay.
    g.until(lambda: g.w('photo_dirty') != 0, 120, 'white transition photo upload')
    assert jobs() == [(16, 1, 480), (144, 1, 224), (0, 0, 2048)]
    for row in range(24):
        queued = jobs()
        assert g.w('add_level') == 31 and g.w('cur_text') == 0
        assert queued and queued[-1] == (row * 1024, 0, 2048), (row, queued)
        assert sum(job[2] for job in queued) <= 3072
        if row == 23:
            # The final row is queued and the cursor is at the end of the span table.
            assert g.w('photo_dirty') == 0 and g.w('photo_next') == 48
        g.run(1)
    assert g.w('photo_dirty') == 0 and g.w('job_head') == g.w('job_tail')
    assert g.w('add_level') == 29
    rec['photo_upload_frames'] = 24
    shot(g, 'photo_ready', settle=False)
    g.until(lambda: g.state() == 'WAIT' and g.w('cur_text') == 1)
    assert g.w('sil_key') != 0xFFFF and g.w('add_level') == 0

    # A beats START at a paragraph. Holding B over a previously unread paragraph cannot
    # shorten the timed wait or reveal the following unread paragraph.
    g.run(2)
    g.run(1, ('A', 'START'))
    assert g.state() == 'BUSY' and g.w('wait_remaining') == 12
    for remaining in range(11, 0, -1):
        g.run(1, ('B',))
        assert g.state() == 'BUSY' and g.w('wait_remaining') == remaining
    g.run(1, ('B',))
    assert g.state() == 'TYPE' and g.w('cur_text') == 2 and not g.w('instant')
    rec['normal_wait_frames'] = 12

    # An A edge reveals the paragraph. The same press, even held, cannot dismiss the wait mark.
    g.run(1, ('A',))
    assert g.w('instant') == 1
    g.run(20, ('A',))
    assert g.state() == 'WAIT' and g.w('cur_text') == 2
    seed = g.sram_image()
    assert is_read(seed, 0) and is_read(seed, 1) and not is_read(seed, 2)

    # A press during paced choice drawing reaches pad_carry. The choice flushes it on entry.
    g.run(1)
    g.run(1, ('A',))
    g.run(4)
    g.run(1, ('A', 'DOWN', 'START'))
    assert g.w('pad_carry') & 0x1480 == 0x1480
    g.until(lambda: g.state() == 'CHOICE')
    assert (g.w('opt_sel'), g.w('pad_carry'), g.w('pad_new'), g.w('pad_rep')) == (0, 0, 0, 0)
    queued = jobs()
    assert queued[0] == (0x7C00, 0, 2048) and queued[1:], queued

    # Direction beats A and START. Held A/START do not become new edges on the next frame.
    g.run(9, ('A', 'UP', 'START'))
    assert g.state() == 'CHOICE' and g.w('opt_sel') == 2
    shot(g, 'choice_moved')
    g.run(1, ('A', 'START'))
    g.until(lambda: g.state() == 'WAIT' and g.w('cur_text') != 2)
    assert g.layout['texts'][str(g.w('cur_text'))]['label'] == 'third'
    shot(g, 'choice_accepted')
    finish(g, rec.setdefault('ordered', {}))

    # Replay the same battery and input twice. A read page gets two full frames. B is
    # sampled again at the timed wait, so releasing it there restores the full duration.
    def skip(name, hold):
        player = new(name, sram=seed, build=build)
        player.new_game()
        # Confirming names advances the global journal before the skip begins.
        before_skip = player.sram_image()
        start = player.frame
        pages = []
        for _ in range(600):
            player.run(1, ('B',))
            if player.state() == 'WAIT':
                pages.append((player.frame - start, player.w('cur_text'), player.w('wait_remaining')))
            if player.state() == 'BUSY' and player.w('wait_remaining') == 12:
                break
        else:
            raise Stuck('B did not reach the timed wait')
        assert [(text, left) for _, text, left in pages] == [(0, 2), (0, 1), (1, 2), (1, 1)]
        assert pages[0][0] + 1 == pages[1][0] and pages[2][0] + 1 == pages[3][0]
        duration = 1 if hold else 12
        player.run(duration - 1, ('B',) if hold else ())
        assert player.state() == 'BUSY' and player.w('wait_remaining') == (12 if hold else 1)
        player.run(1, ('B',) if hold else ())
        assert player.state() == 'TYPE' and player.w('cur_text') == 2 and player.w('ff') == 0
        player.until(lambda: player.state() == 'WAIT')
        timeline = (pages, player.frame - start)
        player.run(30, ('B',))
        assert player.state() == 'WAIT' and player.w('cur_text') == 2 and player.w('cur_read') == 0
        shot(player, 'unread')
        sram = finish(player, rec.setdefault(name, {}))
        play = [*range(0x100, 0x200), *range(0x500, 0x600)]          # the bookmark of the play follows the reading
        assert [b for a, b in enumerate(sram) if a not in play] == [b for a, b in enumerate(before_skip) if a not in play]
        assert slot_block(sram, 0)['id'] == 2
        return timeline

    hold = skip('scheduler_hold', True)
    assert skip('scheduler_repeat', True) == hold
    assert (build / 'shots/scheduler_hold/unread.png').read_bytes() == (build / 'shots/scheduler_repeat/unread.png').read_bytes()
    release = skip('scheduler_release', False)
    assert release[0] == hold[0] and release[1] - hold[1] == 11
    rec['skip_wait_frames'] = 1
    rec['frames_to_unread'] = hold[1]
    return rec


DIM_STORY = asm_const('DIM_STORY')


def test_reading_controls():
    """The photo fades in already dimmed for the text and keeps that brightness through it (no step down when
    the text comes); the text is ink with a shadow one pixel right, down and diagonal.  L held shows the photo
    alone at its own brightness; R changes nothing; the menu dims as before."""
    import numpy as np
    from vramview import text_indices

    g = new('reading_controls', sram=bytes(8192))
    bus = g.layout['pictures'].index('bus')
    fade_levels = []

    def observe(game):
        if game.w('pic_cur') == bus and not game.w('blanked'):
            fade_levels.append(game.w('bright'))
            assert game.w('dim_cur') == DIM_STORY, 'the brightness of the picture changed'

    g.observers.append(observe)
    g.new_game()
    g.until(lambda: g.state() == 'WAIT', 3000, 'first paragraph')
    g.run(12)
    g.observers.remove(observe)
    assert min(fade_levels) < 15 and max(fade_levels) == 15, fade_levels
    assert g.w('dim_cur') == DIM_STORY and g.w('reg_cgadsub') == 0x81, 'the photo is not dimmed under the text'
    assert g.w('chapter_cur') == 0, 'the prologue must still label bookmarks'
    g.until(lambda: g.w('blink') & 32 and not g.w('mark_on'), 80, 'blank wait mark')
    g.run(4)
    text = text_indices(g.e.vram)
    ink = text == 1
    shadow = np.zeros_like(ink)
    shadow[:, 1:] |= ink[:, :-1]
    shadow[1:, :] |= ink[:-1, :]
    shadow[1:, 1:] |= ink[:-1, :-1]
    assert np.any(ink) and np.array_equal(text == 2, shadow & ~ink), 'the text shadow is missing'

    # Continue to the settled scene with the first figure.
    for _ in range(2000):
        if g.state() == 'WAIT' and g.w('sil_key') != 0xFFFF:
            break
        if g.state() in ('TYPE', 'WAIT'):
            g.tap('A', 1, 1)
        else:
            g.run(1)
    else:
        raise Stuck('first figure did not appear')
    g.run(4)
    text_id = g.w('cur_text')
    # First line, away from the blinking page marker. Its left edge contains
    # only the photo, since the text bitmap starts at x=8.
    sample = lambda: g.screen()[16:32].copy()
    normal = sample()
    shot(g, 'normal', settle=False)
    assert g.w('dim_cur') == DIM_STORY
    g.run(20, ('R',))
    assert g.w('dim_cur') == DIM_STORY and np.array_equal(sample(), normal), 'R changed the view'

    g.run(20, ('L',))
    scenic = g.screen().copy()
    assert g.w('reg_tm') == 1 and g.w('dim_cur') == 0
    assert not np.array_equal(scenic[16:32], normal), 'L did not remove the text'
    assert scenic[16:32, :8].mean() > normal[:, :8].mean(), 'L did not show the photo at its own brightness'
    shot(g, 'hold_l', settle=False)
    g.run(20, ('L', 'R'))
    assert g.w('reg_tm') == 1 and g.w('dim_cur') == 0, 'L and R together: as L'
    g.run(20)
    assert np.array_equal(sample(), normal) and g.w('cur_text') == text_id and g.state() == 'WAIT'
    shot(g, 'released', settle=False)

    assert g.advance() == 'CHOICE'
    g.run(6, ('L',))
    assert g.w('reg_tm') == 1
    g.run(1, ('L', 'START'))
    for _ in range(300):
        if g.state() == 'MENU':
            break
        g.run(1, ('L',))
    else:
        raise Stuck('START did not open the menu during L')
    g.run(20, ('L', 'R'))
    assert g.w('reg_tm') == 3 and g.w('dim_cur') == 15, 'shoulder buttons affected the menu'
    shot(g, 'menu_with_shoulders_held', settle=False)
    rec = dict(story_dim=DIM_STORY, held_l_dim=0, held_l_layers=1)
    finish(g, rec)
    return rec


def test_silhouette_updates():
    """Figure changes dissolve monotonically; photo and unchanged pixels stay fixed."""
    import numpy as np
    from vramview import photo_indices

    g = new('sil_live', sram=bytes(8192))
    g.new_game()
    g.until(lambda: g.state() == 'WAIT', 3000, 'first paragraph')
    g.run(12)
    picture = g.w('pic_cur')
    initial_tiles = bytes(g.e.vram[:49152])
    previous_tiles = initial_tiles
    # The fixture's figures start at photo row 4 or lower. This strip is above
    # them and left of the BG2 text bitmap, so only a photo/display change can alter it.
    rom = (B / 'yonaki.sfc').read_bytes()
    table = g.L['SilTable'] & 0x7FFF
    assert all(rom[table + i * 8 + 1] >= 4 for i in range(len(g.layout['silhouettes'])))
    probe = lambda: g.screen()[16:48, :8].copy()
    previous = probe()
    busy_frames = 0
    updates = 0
    was_busy = False
    streamed = False
    animation = []
    phase_frames = {}
    transitions = []

    def observe(game):
        nonlocal previous, busy_frames, updates, was_busy, streamed
        assert game.w('pic_cur') == picture, 'fixture changed its background too early'
        current = probe()
        busy = game.state() == 'BUSY'
        if busy:
            if not was_busy:
                updates += 1
                streamed = False
                animation.clear()
                phase_frames.clear()
                game.shot(game.shots / f'update_{updates}_prepare.png')
            busy_frames += 1
            assert np.array_equal(current, previous), 'background changed during a silhouette update'
            assert game.w('bright') == 15 and game.w('dim_cur') == DIM_STORY, 'silhouette update changed the dim'
            phase = game.w('sil_phase')
            if 1 <= phase <= 8:
                phase_frames[phase] = phase_frames.get(phase, 0) + 1
                tiles = bytes(game.e.vram[:49152])
                if not animation or animation[-1] != tiles:
                    animation.append(tiles)
                if phase in (4, 8) and phase_frames[phase] == 4:
                    game.shot(game.shots / f'update_{updates}_phase_{phase}.png')
            if not streamed and game.w('sil_pending'):
                streamed = True
                game.shot(game.shots / f'update_{updates}_transfer.png')
        else:
            previous = current
        was_busy = busy

    g.observers.append(observe)
    slots = lambda: tuple(g.w('sil_key', i * 2) for i in range(4))
    last = slots()
    counts = []
    for _ in range(10000):
        state = g.state()
        if state == 'WAIT':
            current = slots()
            if current != last:
                counts.append(sum(k != 0xFFFF for k in current))
                last = current
                shot(g, f'settled_{len(counts)}')
                tiles = bytes(g.e.vram[:49152])
                assert tiles != previous_tiles, 'figure geometry did not reach VRAM'
                assert tiles == g.wram(0x10000, 49152), 'VRAM differs from the prepared composition'
                before, after = photo_indices(previous_tiles), photo_indices(tiles)
                changed = before != after
                progress = []
                for frame in animation + [tiles]:
                    pixels = photo_indices(frame)
                    assert np.all((pixels == before) | (pixels == after)), 'dissolve corrupted a pixel or changed a fixed pixel'
                    progress.append(int(np.count_nonzero((pixels == after) & changed)))
                assert all(a <= b for a, b in zip(progress, progress[1:])), 'figure flickered back to the old state'
                levels = len(set(p for p in progress if 0 < p < int(changed.sum())))
                assert levels >= 7, ('figure still popped', levels, progress)
                assert set(phase_frames) == set(range(1, 9)) and min(phase_frames.values()) >= 4, phase_frames
                transitions.append(dict(changed_pixels=int(changed.sum()), intermediate_levels=levels,
                                        animation_frames=sum(phase_frames.values())))
                previous_tiles = tiles
                if len(counts) == 4:
                    break
            g.tap('A', 1, 1)
        elif state == 'TYPE':
            g.tap('A', 1, 1)
        else:
            g.run(1)
    assert counts == [1, 3, 2, 0], counts
    assert updates == 4 and busy_frames > 4, (updates, busy_frames)
    assert previous_tiles == initial_tiles, 'clearing figures did not restore the original photo'
    rec = dict(updates=updates, busy_frames=busy_frames, visible_figures=counts, transitions=transitions)
    finish(g, rec)
    return rec


def test_real():
    """The real scenario: build, boot, and play every ending of tests/yonaki/routes.py's plan."""
    buildrom.build(ROOT / 'build/yonaki', None, ['--quiet'])
    lay = json.loads((ROOT / 'build/yonaki/layout.json').read_text())
    order, missing = routes.plan(lay)
    rec = dict(missing=missing, order=[])
    sram = bytes(8192)
    for n in order:
        g = new(f'real_{n["ending"]}', sram=sram, build=ROOT / 'build/yonaki')
        g.title()
        g.title_pick(3 if n['start'] == 'omake' else 0)
        t = time.time()
        g.play(n['path'])
        g.run(240)
        shot(g, 'ending')
        g.ending_to_title()
        r = {}
        sram = finish(g, r)
        r['seconds'] = round(time.time() - t, 1)
        rec[n['ending']] = r
        rec['order'].append(n['ending'])
    assert not missing, missing
    g = new('real_list', sram=sram, build=ROOT / 'build/yonaki')
    g.title()
    assert 3 in g.title_items(), 'おまけ not on the title'
    g.title_pick(2)
    g.until(lambda: g.state() == 'ENDLIST', 300, 'list')
    shot(g, 'page1')
    g.tap('RIGHT', 2, 2)
    g.until(lambda: g.w('list_page') == 1 and g.state() == 'ENDLIST', 300, 'page 2')
    shot(g, 'page2')
    g.tap('B', 2, 4)
    g.title()
    finish(g, rec.setdefault('list', {}))
    return rec


def test_coverage():
    """The fixture uses every op, transition, effect, silhouette position / colour and condition kind."""
    lay = json.loads((B / 'layout.json').read_text())
    ops = lay['ops']
    kinds = {o[0] for o in ops}
    want = {'text', 'blank', 'page', 'bg', 'sil', 'silclear', 'bgm', 'se', 'amb', 'fx', 'set', 'clr', 'setg', 'clrg',
            'if', 'goto', 'choice', 'end', 'chapter', 'ask', 'title'}
    assert want <= kinds, want - kinds
    assert {o[2] for o in ops if o[0] == 'bg'} >= {'cut', 'fade', 'white', 'mosaic', 'keep'}
    assert {o[1] for o in ops if o[0] == 'fx'} >= {'shake', 'flash', 'redflash', 'ripple_on', 'ripple_off', 'dark',
                                                   'light', 'wait', 'out', 'play'}
    assert {o[1][:1] for o in ops if o[0] == 'sil'} >= {'l', 'c', 'r', 'x'}
    assert {o[3] for o in ops if o[0] == 'sil'} >= {'blue', 'white', 'red'}
    assert any(o[0] == 'sil' and o[2] is None for o in ops)
    conds = [c for o in ops if o[0] == 'choice' for opt in o[2] for c in opt[0]]
    assert any(c[2] for c in conds) and any(c[1] for c in conds) and any(not c[2] for c in conds)
    assert any(o[0] == 'if' and o[1][1] for o in ops) and any(o[0] == 'if' and o[1][2] for o in ops)
    assert any(len(o[2][k][1]) == 2 for o in ops if o[0] == 'choice' for k in range(len(o[2])))
    assert any(len(t['pages']) > 1 for t in lay['texts'].values()), 'no paragraph longer than a page'
    assert any(o[0] == 'choice' and o[3] for o in ops), 'no inline choice'
    assert any(o[0] == 'ask' and o[4] for o in ops), 'no @ask with a default'
    return dict(ops=sorted(kinds))


TESTS = [test_coverage, test_boot, test_opening, test_demo, test_corrupt, test_endings, test_endings_list, test_save_load, test_recovery, test_chapters,
         test_names, test_name_layout, test_choices, test_fastforward, test_speed, test_effects, test_scheduler,
         test_reading_controls, test_silhouette_updates]


def main():
    buildrom.build_fixture()
    tests = TESTS + ([test_real] if REAL else [])
    if args:
        tests = [t for t in tests if t.__name__ in args or t.__name__[5:] in args]
    failed = 0
    for t in tests:
        t0 = time.time()
        try:
            r = t()
            results[t.__name__] = dict(ok=True, seconds=round(time.time() - t0, 1), **(r or {}))
            print(f'ok    {t.__name__} ({time.time() - t0:.1f} s)')
        except Exception as e:
            failed += 1
            results[t.__name__] = dict(ok=False, error=f'{type(e).__name__}: {e}', trace=traceback.format_exc())
            print(f'FAIL  {t.__name__}: {type(e).__name__}: {e}')
            traceback.print_exc()
    rom = (B / 'yonaki.sfc').read_bytes()
    import hashlib
    (B / 'tests.json').write_text(json.dumps(dict(rom_sha256=hashlib.sha256(rom).hexdigest(), results=results),
                                             ensure_ascii=False, indent=1, default=str) + '\n')
    print(f'{len(tests) - failed}/{len(tests)} passed; build/yonaki-test/tests.json')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
