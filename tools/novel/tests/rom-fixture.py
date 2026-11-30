"""Build local-only preview inputs and capture equivalent native Snes9x 1.63 runs."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'tools/yonaki/preview'), str(ROOT / 'tests/yonaki')]
from buildrom import build
from drive import Driver
from prepare import prepare
from rom import build_preview

SCRIPT = """*start
@bg bus cut
@sil chihiro c
@bgm journey
@set ready
@setg heard
航は窓を見た。
@choice
> 戻る -> alternate
> {ready} 進む -> branch

*branch
@ifnot ready other
@ifg heard review
@goto other

*review
@se bell
@fx wait 30
@page
千尋は鐘を聞いた。
@end T01

*alternate
@clr ready
@clrg heard
@bg black cut
@silclear
@bgm stop
@goto review

*other
@title
"""
EDITS = [('進む ->', '続ける ->'), ('@se bell', '@se clock3'), ('千尋は鐘を聞いた。', '千尋は遠い音を聞いた。')]
SNES_MASKS = [0x8000, 0x4000, 0x2000, 0x1000, 0x800, 0x400, 0x200, 0x100, 0x80, 0x40, 0x20, 0x10]
STATE_NAMES = ('ui_state', 'bright', 'cur_text', 'opt_sel', 'pic_cur', 'sil_key', 'sil_id',
               'music_cur', 'gflags', 'lflags', 'names', 'vp')


def capture(folder):
    game = Driver(folder)
    game.e.record_audio = True
    moments = {}
    cue = None
    timeline = {}
    cue_number = game.layout['sfx'][next(op[1] for op in game.layout['ops'] if op[0] == 'se')]

    def observe(g):
        nonlocal cue
        for name, reached in [('title', g.state() == 'TITLE' and g.w('bright') == 15),
                              ('music', g.w('music_cur') == game.layout['songs']['journey']),
                              ('choice', g.state() == 'CHOICE')]:
            if reached:
                timeline.setdefault(name, g.frame)
        if g.w('snd_last') == cue_number and cue is None:
            cue = g.frame

    def moment(name):
        game.run(8)
        frame = game.screen()
        assert frame.shape == (224, 256, 3), frame.shape
        (folder / f'{name}.rgb').write_bytes(frame.tobytes())
        moments[name] = dict(frame=game.frame, state={key: game.w(key) for key in STATE_NAMES},
                             names=list(game.b('names', 20)))

    try:
        game.observers.append(observe)
        game.new_game()
        assert game.advance() == 'CHOICE'
        game.tap('DOWN', 2, 3)
        assert game.w('opt_sel') == 1
        moment('choice')
        game.tap('A', 2, 2)
        game.until(lambda: game.state() == 'WAIT' and game.w('cur_text') == 1, 600, 'edited paragraph')
        moment('paragraph')
        assert cue is not None
        game.run(85)
        (folder / 'audio.s16le').write_bytes(game.e.audio_pcm)
        trace = dict(moments=moments, timeline=timeline, cue=cue, cueNumber=cue_number,
                     musicNumber=game.layout['songs']['journey'],
                     masks=[sum(bit for index, bit in enumerate(SNES_MASKS) if mask & (1 << index))
                            for mask in game.masks])
        (folder / 'trace.json').write_text(json.dumps(trace) + '\n')
    finally:
        game.e.close()


def main(out):
    out.mkdir()
    package = out / 'fixture.yonaki-preview.zip'
    prepare(package, ['bus'], ['chihiro'])
    script = SCRIPT
    for name in ('original', 'edited'):
        folder = out / name
        scenario = folder / 'project/scenario'
        scenario.mkdir(parents=True)
        (scenario / '01.txt').write_text(script)
        endings = scenario.parent / 'endings.txt'
        endings.write_text('T01 true main おわり\n')
        native = build(folder, scenario, ['--unknown-sound-error'])
        assert native.read_bytes() == build_preview(package, scenario, endings)
        marked = build_preview(package, scenario, endings, 'review')
        (folder / 'marker.sfc').write_bytes(marked)
        capture(folder)
        for old, new in EDITS:
            script = script.replace(old, new)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
