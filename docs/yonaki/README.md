# 夜鳴き鐘 (Yonaki Kane)

An original sound novel for the Super Famicom. On the last night of 水明館 (Suimeikan), a lone inn deep in the mountains that still carries the air of the Shōwa era, a typhoon cuts the inn off, and people die as if re-enacting the legend of おゆらさま (Oyura-sama). "I" (僕), a rookie reporter for a travel magazine, chases the truth with the photographer 早瀬千尋 (Hayase Chihiro).

- ROM: [`dist/yonaki.sfc`](../../dist/yonaki.sfc) (LoROM 4 MiB, 8 KiB battery-backed SRAM, no copier header)
- Saves (bookmarks, read marks, endings) belong to one build: a battery from another build starts fresh. See [save format and recovery](ENGINE.md#save-format-and-recovery).
- Design (spoilers): [DESIGN.md](DESIGN.md). Engine: [ENGINE.md](ENGINE.md). Music: [music/README.md](music/README.md)
- [Performance baseline and Kamaitachi no Yoru research](PERFORMANCE_BASELINE.md)

## How to play
- A: advance text / select. Up/down: choices (each is prefixed with a letter A, B, C…; most of them finish the sentence above them). Hold B: fast-forward through text already read (stops at unread text). Hold L: hide the text and see the photo at its own brightness. START: menu (文字の速さ "text speed", タイトルへ "to the title").
- At power-on an opening plays (any button skips it to the title).
- Title: はじめる (start) / 結末の一覧 (list of endings) / おまけ (bonus; after it is unlocked). A or START chooses. Left alone for 20 seconds, the title plays a demo (five, in turn); any button returns to the title.
- はじめる: choose one of three bookmarks (藍, 朱, 萌黄) with left / right and A (B: back). A play belongs to its bookmark: an empty one starts a new game; one in use offers つづきから (continue) / はじめから (start again). The game saves by itself, as SFC Kamaitachi no Yoru does: the bookmark follows each paragraph and choice of the play. Once a play of a bookmark has reached an ending, it offers 各章のはじめから: any chapter its plays reached, started again.
- A new game: the inn's guest register shows the names (このまま始める "start as they are" / 名前を書きなおす "write them again"). To write them again: choose the given name of the protagonist 結城○○ (initially 航 (Wataru); the family name 結城 is fixed) and of the heroine 早瀬○○ (initially 千尋 (Chihiro); the family name 早瀬 is fixed), up to 4 characters each. Pick a character with the D-pad and enter it with A; B erases one character; L / R or the かな / カナ / 漢字 (hiragana / katakana / kanji) buttons below switch the character set; START or 決定 (confirm) decides; B on an empty first name goes back to the register with the names as they were. In the register, A or START chooses and B goes back to the bookmarks. The chosen names are pre-filled from then on and are also stored in bookmarks.
- The story branches on your choices; guide it badly and you reach a bad ending without getting to the truth. At the end you name the killer yourself, typing the name on the same grid as the name entry.
- After you see the true ending of the main story, new options appear among the main story's choices and lead into other scenarios.

## Contents
| | |
|---|---|
| Scenario | Main story (prologue to chapter 5), おゆら篇 (the Oyura chapter; supernatural), 千鶴篇 (the Chizuru chapter; Shōwa 44 = 1969), bonus 編集部篇 (the editorial-office chapter). About 65,000 characters, about 2,400 paragraphs, 49 choice points |
| Endings | 20 (main story 14, おゆら篇 3, 千鶴篇 2, bonus 1) |
| Backgrounds | 43 photo-like backgrounds (made with Codex CLI image generation; sources and prompts in [ART.json](../../assets/yonaki/ART.json)) |
| Characters | 100-odd per-scene silhouettes (generated to match each background photo, in poses such as sitting in a seat, kneeling formally before a meal tray, or standing in the bath. [stage.json](../../assets/yonaki/stage.json). Shown as translucent blue, white or red figures) |
| Sound | 18 original songs, 32 sound effects, rain and storm ambience (synthesized from formulas for the SPC700) |

## Build and test
```
make yonaki          # build/yonaki/yonaki.sfc
make yonaki-test     # test playing to all 20 endings with pad input only on Snes9x 1.63 + replay on bsnes 115
make yonaki-release  # copy the ROM that passed the tests to dist/
python3 -I tests/yonaki/shots.py LABEL --follow    # take screenshots from a script label
python3 -I tests/yonaki/routes.py                  # the path of choices to each ending
python3 -I tests/yonaki/music_review.py            # recordings of the songs and sound effects (docs/yonaki/music/review/)
```

## Assets and licenses
- Backgrounds and silhouettes: newly made with Codex CLI's built-in image generation. For the silhouettes, a person was painted into the background photo and that shape was cut out (`tools/yonaki/gen_stage.py`). No real photographs or artwork from existing works are used.
- The title lettering 夜鳴き鐘: images rendered from Yuji Syuku (SIL Open Font License 1.1); 終 ("The End"): from Noto Serif CJK JP (SIL Open Font License 1.1) ([assets/yonaki/logo/](../../assets/yonaki/logo/)).
- Body text glyphs: M+ BITMAP FONTS, 12 dots (free license, [assets/mplus/](../../assets/mplus/)).
- Songs, sound effects, story and characters: all newly made in this repository. No story, characters, lines or music from existing works are used.

## Limitations
- Not tested on real hardware (only on the emulators Snes9x 1.63 and bsnes 115).
- The songs and sound effects were checked through waveforms and numbers, but have not been evaluated by human listening.
- The text is about 65,000 characters, which is short compared with large commercial titles.
- There are no menu sounds.
