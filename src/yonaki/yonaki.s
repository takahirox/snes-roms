; 夜鳴き鐘 -- SFC sound novel (65816, ca65).  docs/yonaki/ENGINE.md describes the whole engine.
;
; Mode 4: BG1 = 8bpp photo 256x192 (768 tiles, map rows 2-25; BG1VOFS by HDMA stretches it over the whole
; screen, a row twice in every 7 lines), BG2 = 2bpp text bitmap 240x192 (30 x 24 tiles from screen x 8, y 16) drawn by the CPU in WRAM.
; The photo tiles live in WRAM ($7F:0000-$BFFF) too: silhouettes are composited there and the changed
; tiles are uploaded again.  Colour math subtracts a fixed colour from BG1 (the dim under the text, dark)
; or adds one to everything (white / red flash, white transitions).
;
; The scheduler in frame.inc advances effects, schedules uploads and sends one sound command per
; frame. NMI consumes the published DMA jobs, applies PPU shadows and records the V counter.
; Long CPU work (picture loads) is done in forced blank or under a full dim, a slice per frame.
;
; Conventions: native mode, X/Y 16 bit, A 16 bit except around byte work, DB = $00, D = $0000.
; Code and tables in bank $00 (SlowROM mirror); the data banks are read at $81-$FF (FastROM, MEMSEL = 1).

.setcpu "65816"
.smart -
.macpack longbranch
.include "const.inc"            ; build/yonaki/ (or the test build) via ca65 -I

; ---------------------------------------------------------------- hardware
INIDISP = $2100
OBJSEL  = $2101
BGMODE  = $2105
MOSAIC  = $2106
BG1SC   = $2107
BG2SC   = $2108
BG3SC   = $2109
BG12NBA = $210B
BG1HOFS = $210D
BG1VOFS = $210E
BG2HOFS = $210F
BG2VOFS = $2110
VMAIN   = $2115
VMADDL  = $2116
VMDATAL = $2118
CGADD   = $2121
CGDATA  = $2122
W12SEL  = $2123
WOBJSEL = $2125
WH0     = $2126
WH1     = $2127
TM      = $212C
TS      = $212D
TMW     = $212E
CGWSEL  = $2130
CGADSUB = $2131
COLDATA = $2132
SETINI  = $2133
SLHV    = $2137
STAT78  = $213F
OPVCT   = $213D
APUIO0  = $2140
APUIO1  = $2141
APUIO2  = $2142
APUIO3  = $2143
WMDATA  = $2180
WMADDL  = $2181
WMADDM  = $2182
WMADDH  = $2183
NMITIMEN = $4200
MDMAEN  = $420B
HDMAEN  = $420C
MEMSEL  = $420D
RDNMI   = $4210
HVBJOY  = $4212
JOY1L   = $4218
DMAP0   = $4300
BBAD0   = $4301
A1T0L   = $4302
A1B0    = $4304
DAS0L   = $4305
DMAP1   = $4310
BBAD1   = $4311
A1T1L   = $4312
A1B1    = $4314
DAS1L   = $4315
DMAP5   = $4350
BBAD5   = $4351
A1T5L   = $4352
A1B5    = $4354
DMAP6   = $4360
BBAD6   = $4361
A1T6L   = $4362
A1B6    = $4364
DMAP7   = $4370
BBAD7   = $4371
A1T7L   = $4372
A1B7    = $4374

PAD_B      = $8000
PAD_Y      = $4000
PAD_SELECT = $2000
PAD_START  = $1000
PAD_UP     = $0800
PAD_DOWN   = $0400
PAD_LEFT   = $0200
PAD_RIGHT  = $0100
PAD_A      = $0080
PAD_X      = $0040
PAD_L      = $0020
PAD_R      = $0010
PAD_DIRS   = $0F00

; VRAM (word addresses)
VRAM_BG1TILES = $0000           ; 768 x 32 words
VRAM_BG2TILES = $6000           ; tiles 0-3 zero (= BG1 tile 768, the blank), 4.. the bitmap
VRAM_TEXT     = $6020
VRAM_BG1MAP   = $7800
VRAM_BG2MAP   = $7C00
BLANK_TILE    = 768

; WRAM
BMP       = $7E2000             ; text bitmap: 24 tile rows x 30 tiles x 16 bytes
BMP_COLS  = 30
BMP_ROW   = 480
BMP_SIZE  = 11520
MAPBUF    = $7E5000             ; BG2 map shadow (32 x 32 words)
BMPSAVE   = $7E5800             ; the bitmap under the START menu
PHOTO     = $7F0000             ; photo tiles (49152 bytes)
; The old picture during a figure dissolve. Split around PHOTO and the menu bitmap.
; 492 + 256 + 20 tiles, without reducing either photo colours or the text bitmap.
SIL_OLD_A = $7E8500
SIL_OLD_B = $7FC000
SIL_STEPS = 8
SIL_STEP_FRAMES = 4             ; at least 32 frames (~0.53 s) of visible transition

PHOTO_ROWS = 24
PHOTO_COLS = 32
PHOTO_SPAN_BYTES = PHOTO_ROWS*2

BOOT_FRAMES = 150
GLYPHS_PER_FRAME = 4
TILES_PER_FRAME = 12
DMA_BUDGET = 3072               ; bytes per V-blank (4096 in wide photo-row jobs ran past line 261; see nmi_end_line_max in the tests)
JOB_MAX   = 24

; text layout (bitmap coordinates: x 0-239 = screen 8-247, y 0-191 = screen 16-207)
GLYPH_W   = 12                  ; advance of a full-width glyph (tools/yonaki/font.py WIDTH; ASCII half)
GLYPH_H   = 13                  ; rows of a glyph (font.py HEIGHT), its advance width at byte 2 * GLYPH_H
TX0       = 4                   ; screen x 12 (a story line is 228 px: tools/yonaki/script.py LINE_PX)
TY0       = 1                   ; menu line n (LineY) at TY0 + 16 n (screen 17 + 16 n): line 11 ends in the bitmap
STORY_TOP = 7                   ; the story page's y (RowY) is TY0 + STORY_TOP + page px (screen 24 + px): 8 lines
                                ; with their shadow span bitmap rows 8-182, 8 px under the photo's top, 9 over its bottom
MARK_W    = 9                   ; advance of the wait marks (tools/yonaki/build.py MARK_W): one fits after a full line
LINE_PX   = 23                  ; story lines this far apart (tools/yonaki/script.py PAGE_LINES)
PAGE_LINES = 8                  ; story lines a page (tools/yonaki/script.py PAGE_LINES)
PAGE_PX   = PAGE_LINES * LINE_PX
GAP_PX    = 8                   ; an empty script line, and the space between the text and the options
; An option line is three tile rows, its ink and shadow in the first two: the highlight (the map's palette, a tile
; row at a time) then takes one option and nothing of the text or option next to it.
OPT_PX    = 24
OPT_PHASE = (32 - TY0 - STORY_TOP) & 7  ; page px of an option line, mod 8 (its ink starts a tile row)
OPT_END   = 192 - GLYPH_H - 1 - TY0 - STORY_TOP + OPT_PX  ; options end (page px, OPT_PX after the last line) by this
                                ; (8 lines from OptStart on an empty page)
BG_KEEP   = 4                   ; @bg mode: the picture changes under the text (tools/yonaki/build.py BGMODE)
CHOICE_X  = TX0 + GLYPH_W       ; option letter (cursor at TX0)
OPT_TEXT_X = CHOICE_X + 16      ; option text (tools/yonaki/script.py CHOICE_PX)
OPT_DELAY = 12                  ; frames before the next option comes (B held: at once)
DIM_STORY = 3                   ; BG1 dim under the story's text (L held: none)
DIM_MENU  = 15
DIM_SPOT  = 12                  ; the bookmarks out of the light (ShioriScreen)
SPOT_STEP = 6                   ; px a frame the light moves to another bookmark
TITLE_FADE = 4                  ; frames a brightness step while the title picture comes up (the menu after it)
DEMO_IDLE = 1200                ; frames on the title without a button before the demo plays
DEMO_WAIT = 90                  ; frames the demo reads a paragraph or looks at a choice before it presses A
DEMO_FRAMES = 3600              ; the demo ends at the first wait after this many frames
MENU_IDLE = $FFFE               ; MenuLoop: nothing pressed for DEMO_IDLE frames (menu_idle set)

; ui_state (for the tests)
ST_BOOT = 0
ST_TITLE = 1
ST_TYPE = 2
ST_WAIT = 3
ST_CHOICE = 4
ST_MENU = 5
ST_SLOTS = 6
ST_ENDLIST = 7
ST_ENDING = 8
ST_BUSY = 10
ST_CONFIRM = 11
ST_NAME = 12
ST_WELCOME = 13                 ; the guest register before a new game (NameConfirm)
ST_RESUME = 14                  ; a bookmark in use: つづきから / 各章のはじめから / はじめから (ShioriScreen)
ST_CHAPTERS = 15                ; 各章のはじめから: the chapters the bookmark has reached (ShioriChapters)

; ---------------------------------------------------------------- variables
.segment "ZEROPAGE"
p0:       .res 4               ; long pointers
p1:       .res 4
p2:       .res 4
vp:       .res 4               ; script pointer
t0:       .res 2
t1:       .res 2
t2:       .res 2
t3:       .res 2
t4:       .res 2
t5:       .res 2
t6:       .res 2
t7:       .res 2
g_glyph:  .res 2
g_x:      .res 2
g_y:      .res 2
g_col:    .res 2               ; 0 erase, 1 white, 2 outlined white, 3 grey
g_w:      .res 2
g_addr:   .res 2
g_shift:  .res 2
g_row:    .res 2
g_prev:   .res 2
g_cur:    .res 2
g_w0:     .res 1               ; white mask, 3 bytes
g_w1:     .res 1
g_w2:     .res 1
g_s0:     .res 1               ; shadow mask
g_s1:     .res 1
g_s2:     .res 1
g_pad:    .res 2
g_space:  .res 2               ; extra pixels after each glyph (letter spacing)
s_m0:     .res 2               ; silhouette colour masks
s_m1:     .res 2
s_tr:     .res 2               ; 1: the silhouette is translucent

.segment "BSS"
; statistics for the tests
nmi_count:        .res 2
lag_count:        .res 2
main_count:       .res 2
frame_ready:      .res 2
dma_bytes:        .res 2
dma_bytes_max:    .res 2
dma_deferred:     .res 2
nmi_end_line:     .res 2
nmi_end_line_max: .res 2
vblank_overrun_count: .res 2
spc_ready:        .res 2
text_clip:        .res 2
ui_state:         .res 2
; register shadows (written by the NMI)
inidisp:   .res 2
reg_tm:    .res 2
reg_mosaic: .res 2
reg_cgadsub: .res 2
reg_col_r: .res 2
reg_col_g: .res 2
reg_col_b: .res 2
reg_hofs:  .res 2
reg_stretch: .res 2            ; BG1VOFS's HDMA table (StretchTables: the picture over the whole screen, shaken), 0: off
reg_hdma:  .res 2
reg_hdma_src: .res 2
reg_cgwsel: .res 2             ; $20: no colour math inside window 1 (the light on a bookmark, @fx glimpse's figure)
reg_win:   .res 2              ; window 1's HDMA table in bank 0 (spot_hdma, GlimpseLines), 0: none
win_l:     .res 2              ; window 1 (the light of ShioriScreen)
win_r:     .res 2
spot_hdma: .res 13             ; HDMA table of WH0 / WH1: the light on the bookmarks' lines only (SpotMove)
; input
pad:      .res 2
pad_prev: .res 2
pad_new:  .res 2
pad_rep:  .res 2
pad_carry: .res 2
rep_timer: .res 2
; one blocking event for the main thread (zero between events)
wait_event: .res 2
wait_remaining: .res 2
; DMA jobs (8 bytes: dest, type (0 VRAM, 1 CGRAM) | bank << 8, source, length)
job_head: .res 2
job_tail: .res 2
jobs:     .res JOB_MAX*8
; pending uploads
text_dirty: .res 4             ; text bitmap tile rows 0-23 (bit n = row n)
photo_dirty: .res 2            ; 1: photo upload in progress
photo_next: .res 2             ; byte offset of the next span to upload
photo_spans: .res PHOTO_SPAN_BYTES ; one span per row: start | end << 8, end exclusive, 0 if empty
pal_dirty: .res 2
pal_src:   .res 4              ; long address of the 240 photo colours
tint_dirty: .res 2
tint_up:   .res 4              ; long address of the 112 translucent-figure colours to upload (CGRAM 144)
ui_dirty:  .res 2
map_dirty: .res 2
ui_pal:    .res 32
; effects
bright:    .res 2              ; master brightness 0-15
blanked:   .res 2              ; 1: forced blank
dim_cur:   .res 2
story_active: .res 2           ; reading controls apply in the story, including bookmark resume
story_dim: .res 2              ; the photo's dim in the story (StoryOn): DIM_STORY, 0 in the opening
dark_on:   .res 2              ; @fx dark
menu_dim:  .res 2
add_level: .res 2              ; colour addition (flash / white)
add_red:   .res 2
add_decay: .res 2
shake:     .res 2
glimpse_on: .res 2             ; @fx glimpse: the white leaves out the figure of GlimpseLines
stain_cur: .res 2              ; @fx stain: steps of StainTable taken (subtracted from the photo)
stain_rate: .res 2             ; display frames a step, 0: not running
stain_wait: .res 2
ripple_on: .res 2
ripple_phase: .res 2
mosaic:    .res 2
blink:     .res 2
; the opening (pic.inc): the palette animation of the picture (@fx play)
anim_left: .res 2              ; frames of the playing part still to come
anim_part: .res 2              ; parts played (the next @fx play plays the next one)
anim_frame: .res 2             ; frames played
anim_rate: .res 2              ; display frames a step
anim_wait: .res 2
anim_entry: .res 2             ; its AnimTable entry
anim_ptr:  .res 4              ; long address of the next frame's colours
anim_src:  .res 4              ; the frame to upload
anim_dirty: .res 2
anim_cg:   .res 2              ; CGRAM index of the frame's first colour
; text page
page_line: .res 2              ; px used on the story page (RowY)
cur_line:  .res 2              ; px down the page of the line being typed
str_x0:    .res 2
str_lh:    .res 2              ; PrintStrLH: px between lines
hl_line:   .res 2              ; highlighted line (palette 1) or $FFFF
hl_count:  .res 2
speed:     .res 2              ; 0 slow, 1 normal, 2 fast, 3 instant
type_budget: .res 2
type_timer: .res 2
instant:   .res 2
ff:        .res 2              ; fast-forward (B held over read text)
cur_read:  .res 2
mark_x:    .res 2
mark_y:    .res 2
mark_on:   .res 2
mark_glyph: .res 2
; VM
vm_sp:     .res 2
cur_text:  .res 2              ; text id of the paragraph being shown / waited on
last_text: .res 2              ; last paragraph on the page ($FFFF none)
save_kind: .res 2              ; 1 waiting on a paragraph, 2 on a choice
save_id:   .res 2
save_text: .res 2              ; at a choice: the paragraph before it (redrawn when the bookmark resumes there)
chap_buf:  .res 150            ; the chapter record of cur_slot (save.inc LoadChapters)
start_chapter: .res 2          ; 各章のはじめから: the chapter chosen (ShioriChapters)
lflags:    .res 64             ; local flags (512)
gflags:    .res 4              ; global flags (SRAM copy)
gendings:  .res 4              ; endings seen (SRAM copy)
chapter_cur: .res 2            ; $FFFF none
paragraphs: .res 2             ; paragraphs shown (tests)
endings_reached: .res 2        ; last ending index + 1 (tests)
redraw:    .res 2              ; 1: OpText draws instantly and does not wait (loading a choice)
; choices
opt_count: .res 2
opt_sel:   .res 2
opt_addr:  .res 16             ; target low words
opt_bank:  .res 16
opt_text:  .res 16             ; text pointer low words (bank = opt_tbank)
opt_tbank: .res 16
opt_lines: .res 16
opt_line:  .res 16             ; page px of each option
choice_id: .res 2
; pictures and silhouettes
pic_cur:   .res 2
pic_entry: .res 2              ; PicTable offset of pic_cur
sil_key:   .res 8              ; 4 slots: key ($FF free), silhouette, x tile, colour
sil_id:    .res 8
sil_x:     .res 8
sil_col:   .res 8
sil_dirty: .res 2
sil_phase: .res 2              ; 0 idle, 1..8 ordered dissolve (also observed by tests)
sil_frame: .res 2
sil_scan:  .res 2              ; photo byte offset while backing up / finding changed tiles
sil_end:   .res 2
sil_count: .res 2              ; bytes used in sil_tiles (offset, changed plane-pair bits)
sil_index: .res 2
sil_pending: .res 2            ; dissolve tiles awaiting V-blank DMA
sil_upload: .res 2
sil_planes: .res 2
sil_group: .res 2
sil_work:  .res 2
sil_tiles: .res 768*4
sil_tail:  .res $500           ; last 20 tiles of the old picture
sil_pal_old: .res 4            ; ROM palette before the change
sil_pal_new: .res 4
sil_pal:   .res 224            ; intermediate translucent-figure colours
tint_ok:   .res 2              ; 1: the picture has translucent-figure colours
tint_col:  .res 2              ; the colour drawn translucent (0 blue, 1 white, 2 red)
sil_spans: .res PHOTO_SPAN_BYTES ; spans composited onto the current WRAM photo
reg_c0:    .res 2              ; columns / top row composited last time
reg_c1:    .res 2
reg_top:   .res 2
new_c0:    .res 2
new_c1:    .res 2
new_top:   .res 2
rs_top:    .res 2              ; RestoreRows arguments and state
rs_c0:     .res 2
rs_c1:     .res 2
rs_row:    .res 2              ; byte offset of the row being restored
rs_bytes:  .res 2
c_x:       .res 2              ; Composite state
c_row:     .res 2              ; byte offset into sil_spans
c_ty:      .res 2
c_start:   .res 2
c_next:    .res 2              ; offset of the next packed mask row
c_idx:     .res 2              ; offset of the next tile index, or 0 for raw spans
c_dest:    .res 2              ; WRAM photo byte offset of the current tile
c_left:    .res 2
c_n:       .res 2
; sound
snd_queue: .res 16
snd_count: .res 2
spc_toggle: .res 2
snd_sent:  .res 2
snd_last:  .res 2              ; last command delivered to the SPC (tests)
music_cur: .res 2
amb_cur:   .res 2
; menus
menu_sel:  .res 2
menu_count: .res 2
menu_item: .res 16
menu_kind: .res 16
menu_cx:   .res 2
menu_hlc:  .res 2
menu_cancel: .res 2
menu_idle: .res 2              ; 1: MenuLoop returns MENU_IDLE after DEMO_IDLE frames without a button (the title)
idle_frames: .res 2
; the opening and the title's demo: the script plays itself (ReadPad presses A) until a button or DEMO_FRAMES
demo_on:   .res 2
demo_quit: .res 2              ; 1: back to the title at the next wait
fade_step: .res 2              ; frames a brightness step of a @bg fade
demo_timer: .res 2             ; frames in the current wait
demo_frames: .res 2
demo_next: .res 2              ; the title's next demo (DemoTable)
list_first: .res 2
list_k:    .res 2
list_i:    .res 2
cur_slot:  .res 2              ; the bookmark of this play (AutoSave writes it), $FFFF none (おまけ)
slot_k:    .res 2              ; the bookmark under the light (ShioriScreen)
spot_on:   .res 2              ; 1: ShioriScreen's light (window 1 at ShioriWin[slot_k], the rest dimmed)
end_index: .res 2
debug_vp:  .res 4              ; (review builds) start address of はじめから
glyph_count: .res 2            ; glyphs drawn in this frame (DrawGlyph paces itself)
work_count: .res 2             ; silhouette tiles composited in this frame
boot_frames: .res 2            ; frames the sound driver upload took
slot_valid: .res 6
list_page: .res 2
saved_line: .res 2
saved_hl:  .res 2
saved_hlc: .res 2
BOOKMARK_CHAPTER = 20          ; chapter offset in the SRAM bookmark payload
; The chapters of a bookmark (record CHAPTER_RECORD + slot): the endings its plays reached (a count), the chapters
; they reached (a bit each), and for each chapter the local flags and the names as the play reached it.
CHAPTER_RECORD = 16
CHAP_DONE = 10
CHAP_MASK = 12
CHAP_NAMES = 14
CHAP_FLAGS = 50
LFLAG_BYTES = (LFLAG_COUNT + 7) / 8
record_id: .res 2
record_generation: .res 2
primary_valid: .res 2
save_ok:   .res 2
loads_done: .res 2
saves_done: .res 2
sram_resets: .res 2            ; bit 0 global, bit 1 read marks were reset at boot
save_buf:  .res 256
; the names the player set (NameEntry): the given names of the hero at +0 and of the heroine at +10, each a length word and NAME_MAX glyphs
names:     .res 30             ; +20: the answer typed at an @ask (length word and NAME_MAX glyphs)
names_old: .res 20             ; the names before the name entry (put back when it is cancelled)
name_left: .res 2              ; glyphs of a name still to come from ReadCode
name_pos:  .res 2              ; offset in names of the next one
ne_field:  .res 2              ; name entry: 0 主人公, 1 ヒロイン
ne_page:   .res 2
ne_row:    .res 2              ; 0..NAME_ROWS-1 the characters, NAME_ROWS the commands
ne_col:    .res 2
ne_i:      .res 2              ; name entry: position in a name
ne_g:      .res 2              ; glyph being typed
ne_ask:    .res 2              ; 1: the entry is the answer of an @ask (one field at +20, ask_prompt above it)
ask_prompt: .res 4             ; long address of the @ask question (an encoded string)
ask_tbl:   .res 4              ; long address of the @ask answers
ask_n:     .res 2
choice_inline: .res 2          ; the choice on screen is inline (its options become the paragraph chosen)
opt_sum:   .res 2              ; tile rows of the options on screen
.ifdef PREVIEW_TARGET
.export preview_hit
preview_hit: .res 2            ; one-shot route marker, read by the preview host
.endif

; ---------------------------------------------------------------- header
.segment "HEADER"
    .byte "YONAKIGANE      "               ; $FFB0: (unused extended header area)
    .byte "YONAKIGANE           "          ; 21 bytes
    .byte $30                          ; LoROM, FastROM
    .byte $02                          ; ROM + RAM + battery
    .byte ROM_SIZE_BYTE
    .byte $03                          ; 8 KiB SRAM
    .byte $00                          ; Japan
    .byte $00                          ; licensee
    .byte $00                          ; version
    .word $FFFF, $0000                 ; checksum complement / checksum (tools/yonaki/romfix.py)
    .word 0, 0                         ; $FFE0
    .word EmptyVector                  ; COP
    .word EmptyVector                  ; BRK
    .word EmptyVector                  ; ABORT
    .word Nmi                          ; NMI
    .word 0
    .word EmptyVector                  ; IRQ
    .word 0, 0                         ; $FFF0
    .word EmptyVector                  ; COP (emulation)
    .word 0
    .word EmptyVector                  ; ABORT
    .word EmptyVector                  ; NMI (emulation)
    .word Reset                        ; RESET
    .word EmptyVector                  ; IRQ/BRK (emulation)

; ---------------------------------------------------------------- reset
.segment "CODE"
EmptyVector:
    rti

.a8
.i16
Reset:
    sei
    clc
    xce
    rep #$38
    .a16
    .i16
    ldx #$1FFF
    txs
    lda #$0000
    tcd
    sep #$20
    .a8
    pha
    plb                         ; DB = $00
    lda #$80
    sta INIDISP
    stz NMITIMEN
    stz HDMAEN
    stz MDMAEN
    lda #$01
    sta MEMSEL                  ; FastROM for the data banks $80-$FF
    ldx #$2101
@clr:
    stz $00,x
    inx
    cpx #$2134
    bne @clr
    lda #$80
    sta INIDISP
    rep #$20
    .a16
    ; low WRAM (not the stack page in use) and $7E:2000-$7F:FFFF
    ldx #$0000
:   stz $0000,x
    inx
    inx
    cpx #$1E00
    bne :-
    lda #$7E
    jsr ClearWramBank
    lda #$7F
    jsr ClearWramBank
    jsr ClearVram
    lda #$80
    sta inidisp
    lda #1
    sta blanked
    sep #$20
    .a8
    lda #$80
    sta NMITIMEN                ; NMI only while the sound driver goes up
    rep #$20
    .a16
    jsr InitSpc
    lda nmi_count
    sta boot_frames
:   lda nmi_count               ; the boot takes BOOT_FRAMES whatever the upload took: the first frame of the
    cmp #BOOT_FRAMES            ; game is the same on every core
    bcc :-
    sep #$20
    .a8
    stz NMITIMEN
    rep #$20
    .a16
    jsr InitPpu
    jsr InitState
.if DEBUG_START
    lda f:$701FF0
    cmp #$4244                  ; "DB"
    bne :+
    lda f:$701FF2
    sta debug_vp
    lda f:$701FF4
    and #$00FF
    sta debug_vp+2
    lda #0
    sta f:$701FF0
:
.endif
    jsr SramBoot
    stz nmi_count
    stz lag_count
    stz nmi_end_line_max
    stz vblank_overrun_count
    sep #$20
    .a8
:   lda HVBJOY
    bmi :-
:   lda HVBJOY
    bpl :-
:   lda HVBJOY
    bmi :-
    lda #$81
    sta NMITIMEN                ; NMI + auto joypad read
    rep #$20
    .a16
.if OPENING_ADDR
    lda #.loword(OPENING_ADDR)  ; the opening (*opening) before the first title
    sta vp
    lda #^OPENING_ADDR
    sta vp+2
    lda #0                      ; the opening's pictures at their own brightness
    jsr AutoPlay
.endif
Main:
    jsr TitleScreen             ; never returns (the VM returns to it)
    bra Main

; ---------------------------------------------------------------- NMI
Nmi:
    rep #$30
    pha
    phx
    phy
    phb
    phd
    sep #$20
    .a8
    lda #$00
    pha
    plb
    lda RDNMI
    rep #$20
    .a16
    lda #$0000
    tcd
    inc nmi_count
    lda frame_ready
    bne @upload
    inc lag_count
    jmp @regs
@upload:
    stz dma_bytes
    ldx job_head
@job:
    cpx job_tail
    beq @jobs_done
    lda dma_bytes
    beq @take
    clc
    adc jobs+6,x
    cmp #DMA_BUDGET+1
    bcc @take
    inc dma_deferred
    bra @jobs_left
@take:
    lda jobs+2,x
    and #$00FF
    bne @cgram
    lda jobs+0,x
    sta VMADDL
    sep #$20
    .a8
    lda #$80
    sta VMAIN
    lda #$01
    sta DMAP0
    lda #$18
    sta BBAD0
    bra @src
@cgram:
    .a16
    sep #$20
    .a8
    lda jobs+0,x
    sta CGADD
    stz DMAP0
    lda #$22
    sta BBAD0
@src:
    lda jobs+3,x
    sta A1B0
    rep #$20
    .a16
    lda jobs+4,x
    sta A1T0L
    lda jobs+6,x
    sta DAS0L
    clc
    adc dma_bytes
    sta dma_bytes
    sep #$20
    .a8
    lda #$01
    sta MDMAEN
    rep #$20
    .a16
    txa
    clc
    adc #8
    tax
    bra @job
@jobs_done:
    ldx #0
    stx job_tail
@jobs_left:
    stx job_head
    lda dma_bytes
    cmp dma_bytes_max
    bcc :+
    sta dma_bytes_max
:   stz frame_ready
@regs:
    sep #$20
    .a8
    lda inidisp
    sta INIDISP
    lda reg_tm
    sta TM
    lda reg_mosaic
    sta MOSAIC
    lda reg_cgadsub
    sta CGADSUB
    lda reg_cgwsel
    sta CGWSEL
    lda reg_col_r
    sta COLDATA
    lda reg_col_g
    sta COLDATA
    lda reg_col_b
    sta COLDATA
    lda reg_hofs
    sta BG1HOFS
    lda reg_hofs+1
    sta BG1HOFS
    lda reg_hdma                ; channel 7: the ripple, channel 6: window 1 (reg_win), channel 5: BG1VOFS
    beq :+
    ldx reg_hdma_src
    stx A1T7L
    lda #$80
:   ldx reg_win
    beq :+
    stx A1T6L
    ora #$40
:   ldx reg_stretch             ; 0 until InitPpu has set channel 5 up
    beq :+
    stx A1T5L
    ora #$20
:   sta HDMAEN
    ; V counter at the end of the work
    lda SLHV
    lda STAT78
    lda OPVCT
    xba
    lda OPVCT
    and #$01
    xba
    rep #$20
    .a16
    sta nmi_end_line
    ldx blanked
    bne @done                   ; forced blank: nothing is drawn, nothing to overrun
    cmp #225
    bcs :+
    inc vblank_overrun_count
    bra @done
:   cmp nmi_end_line_max
    bcc @done
    sta nmi_end_line_max
@done:
    pld
    plb
    ply
    plx
    pla
    rti

; ---------------------------------------------------------------- init
.a16
.i16
; A = WRAM bank ($7E: from $2000, $7F: all) -> zero, by DMA from a fixed zero word (channel 1)
ClearWramBank:
    cmp #$7E
    bne @full
    lda #$2000
    sta WMADDL
    ldx #$E000
    sep #$20
    .a8
    stz WMADDH
    bra @go
@full:
    .a16
    lda #$0000
    sta WMADDL
    ldx #$0000                  ; 65536
    sep #$20
    .a8
    lda #$01
    sta WMADDH
@go:
    lda #$08                    ; fixed source, one register
    sta DMAP1
    lda #<WMDATA
    sta BBAD1
    ldy #.loword(ZeroWord)
    sty A1T1L
    lda #^ZeroWord
    sta A1B1
    stx DAS1L
    lda #$02
    sta MDMAEN
    rep #$20
    .a16
    rts

ClearVram:
    sep #$20
    .a8
    lda #$80
    sta VMAIN
    ldx #$0000
    stx VMADDL
    lda #$09                    ; fixed source, two registers
    sta DMAP0
    lda #$18
    sta BBAD0
    ldx #.loword(ZeroWord)
    stx A1T0L
    lda #^ZeroWord
    sta A1B0
    ldx #$0000                  ; 65536 bytes
    stx DAS0L
    lda #$01
    sta MDMAEN
    stz CGADD
    ldx #512
:   stz CGDATA
    dex
    bne :-
    rep #$20
    .a16
    rts

InitPpu:
    sep #$20
    .a8
    lda #$04                    ; mode 4
    sta BGMODE
    lda #(VRAM_BG1MAP >> 8) & $FC
    sta BG1SC
    lda #(VRAM_BG2MAP >> 8) & $FC
    sta BG2SC
    lda #((VRAM_BG2TILES >> 12) << 4) | (VRAM_BG1TILES >> 12)
    sta BG12NBA
    lda #(VRAM_BG2TILES >> 8) & $FC  ; mode 4 offset-per-tile reads the BG3 map: point it at zero words
    sta BG3SC
    stz OBJSEL
    stz MOSAIC
    stz BG1HOFS
    stz BG1HOFS
    stz BG2HOFS
    stz BG2HOFS
    lda #$FF                    ; V scroll -1: map row 0 on the first line
    sta BG2VOFS
    lda #$03
    sta BG2VOFS
    lda #$03
    sta TM
    stz TS
    stz TMW
    stz W12SEL
    stz CGWSEL                  ; colour math always, with the fixed colour (reg_cgwsel: but in window 1)
    lda #$20                    ; window 1 is the colour window
    sta WOBJSEL
    stz CGADSUB
    lda #$E0
    sta COLDATA
    stz SETINI
    ; HDMA channel 7: BG1HOFS, write twice, the table in bank 0 (RippleTable)
    lda #$02
    sta DMAP7
    lda #<BG1HOFS
    sta BBAD7
    lda #^RippleTable
    sta A1B7
    ; HDMA channel 5: BG1VOFS, write twice, the table in bank 0 (reg_stretch)
    lda #$02
    sta DMAP5
    lda #<BG1VOFS
    sta BBAD5
    lda #^StretchTables
    sta A1B5
    ldx StretchTables+4
    stx reg_stretch
    ; HDMA channel 6: WH0 and WH1 (window 1), the table in bank 0 (reg_win: in WRAM or ROM)
    lda #$01
    sta DMAP6
    lda #<WH0
    sta BBAD6
    stz A1B6
    ; colours 0-15
    stz CGADD
    ldx #0
:   lda f:SysPalette,x
    sta CGDATA
    inx
    cpx #32
    bne :-
    ; BG1 map: rows 2-25 = tiles 0-767, others the blank tile
    lda #$80
    sta VMAIN
    rep #$20
    .a16
    lda #VRAM_BG1MAP
    sta VMADDL
    ldy #0
@r1:
    ldx #0
@c1:
    cpy #2
    bcc @blank1
    cpy #26
    bcs @blank1
    tya
    sec
    sbc #2
    asl a
    asl a
    asl a
    asl a
    asl a
    sta t0
    txa
    clc
    adc t0
    bra @put1
@blank1:
    lda #BLANK_TILE
@put1:
    sta VMDATAL
    inx
    cpx #32
    bne @c1
    iny
    cpy #32
    bne @r1
    ; BG2 map shadow: rows 2-25, columns 1-30 = tiles 4.., others tile 0
    ldx #0                      ; byte offset in the map
    ldy #0                      ; row
@r2:
    stz t1                      ; column
@c2:
    lda #0
    cpy #2
    bcc @put2
    cpy #26
    bcs @put2
    lda t1
    beq @put2
    cmp #31
    bcs @blank2
    tya
    sec
    sbc #2
    sta t0
    asl a
    asl a
    asl a
    asl a
    sec
    sbc t0
    asl a                       ; (row - 2) * 30
    clc
    adc t1
    adc #3                      ; 4 + column - 1
    ora #$2000                  ; priority: above the photo (BG1 has none)
    bra @put2
@blank2:
    lda #0
@put2:
    sta f:MAPBUF,x
    inx
    inx
    inc t1
    lda t1
    cmp #32
    bne @c2
    iny
    cpy #32
    bne @r2
    jsr UploadMapNow
    lda #$03
    sta reg_tm
    rts

; the BG2 map shadow to VRAM now (forced blank)
UploadMapNow:
    sep #$20
    .a8
    lda #$80
    sta VMAIN
    ldx #VRAM_BG2MAP
    stx VMADDL
    lda #$01
    sta DMAP1
    lda #$18
    sta BBAD1
    ldx #.loword(MAPBUF)
    stx A1T1L
    lda #^MAPBUF
    sta A1B1
    ldx #2048
    stx DAS1L
    lda #$02
    sta MDMAEN
    rep #$20
    .a16
    rts

InitState:
    lda #$FFFF
    sta hl_line
    sta cur_slot
    sta music_cur
    sta amb_cur
    sta chapter_cur
    sta last_text
    sta pic_cur
    ldx #6
:   sta sil_key,x
    dex
    dex
    bpl :-
    lda #1
    sta speed
    lda #$E0
    sta reg_col_b
    lda #$40
    sta reg_col_g
    lda #$20
    sta reg_col_r
    ldx #0
:   lda f:SysPalette,x
    sta ui_pal,x
    inx
    inx
    cpx #32
    bne :-
    rts

.include "src/yonaki/frame.inc"

; ---------------------------------------------------------------- uploads
; Queue one job.  t0 dest, t1 type | bank << 8, t2 source, t3 length.
Enqueue:
    ldx job_tail
    cpx #JOB_MAX*8
    bcs @full
    lda t0
    sta jobs+0,x
    lda t1
    sta jobs+2,x
    lda t2
    sta jobs+4,x
    lda t3
    sta jobs+6,x
    txa
    clc
    adc #8
    sta job_tail
    sec
    lda t5
    sbc t3
    sta t5
    rts
@full:
    inc dma_deferred
    rts

; End of frame: palette, map, changed figure tiles, photo rows and text rows within the budget (t5).
PumpUploads:
    lda job_head
    cmp job_tail
    beq :+
    rts                         ; the NMI did not take everything yet
:   stz job_head
    stz job_tail
    lda #DMA_BUDGET
    sta t5
    lda ui_dirty
    beq :+
    stz ui_dirty
    stz t0
    lda #$0001
    sta t1
    lda #.loword(ui_pal)
    sta t2
    lda #32
    sta t3
    jsr Enqueue
:   lda pal_dirty
    beq :+
    stz pal_dirty
    lda #16
    sta t0
    lda pal_src+2
    xba
    and #$FF00
    ora #$0001
    sta t1
    lda pal_src
    sta t2
    lda #480
    sta t3
    jsr Enqueue
:   lda anim_dirty                  ; a frame of the picture's animation (after the photo colours)
    beq :+
    stz anim_dirty
    ldx anim_entry
    lda anim_cg
    sta t0
    lda anim_src+2
    xba
    and #$FF00
    ora #$0001
    sta t1
    lda anim_src
    sta t2
    lda a:1,x
    sta t3
    jsr Enqueue
:   lda tint_dirty                  ; after the photo colours, which it overwrites in part
    beq @map
    stz tint_dirty
    lda #144
    sta t0
    lda tint_up+2
    xba
    and #$FF00
    ora #$0001
    sta t1
    lda tint_up
    sta t2
    lda #224
    sta t3
    jsr Enqueue
@map:
    lda map_dirty
    beq @photo
    stz map_dirty
    lda #VRAM_BG2MAP
    sta t0
    lda #$7E00
    sta t1
    lda #.loword(MAPBUF)
    sta t2
    lda #2048
    sta t3
    jsr Enqueue
@photo:
    lda sil_pending
    jeq @photo_rows
@sil:
    lda job_tail
    cmp #JOB_MAX*8
    jcs @sil_done
    lda t5
    cmp #64
    bcc @sil_done
    ldx sil_upload
    lda sil_tiles,x
    sta t2
    lsr a
    sta t0
    lda t2
    jsr SilOldPointer           ; p1 points at the progressively dissolved tile
    lda p1
    sta t2
    lda p1+2
    xba
    and #$FF00
    sta t1
    lda #64
    sta t3
    lda sil_tiles,x
    sta t4
@sil_group:
    lda sil_upload
    clc
    adc #4
    sta sil_upload
    cmp sil_count
    beq @sil_enqueue
    lda t2
    clc
    adc t3                     ; a source bank boundary ends the group
    bcs @sil_enqueue
    lda t3
    clc
    adc #64
    cmp t5
    beq :+
    bcs @sil_enqueue
:   ldx sil_upload
    lda t4
    clc
    adc #64
    cmp sil_tiles,x
    bne @sil_enqueue
    sta t4
    lda t3
    clc
    adc #64
    sta t3
    bra @sil_group
@sil_enqueue:
    jsr Enqueue
    lda sil_upload
    cmp sil_count
    jcc @sil
    stz sil_pending
@sil_done:
    rts
@photo_rows:
    lda photo_dirty
    beq @text
    ldx photo_next
@span:
    cpx #PHOTO_SPAN_BYTES
    beq @photo_done
    lda photo_spans,x
    bne @job
    inx
    inx
    bra @span
@job:
    stx photo_next
    ldy job_tail
    cpy #JOB_MAX*8
    bcs @done
    jsr PhotoSpanDMA
    lda t3
    cmp t5
    beq :+
    bcs @text
:   inx
    inx
    stx photo_next
    lda t2
    lsr a                       ; VRAM word address
    sta t0
    lda #$7F00
    sta t1
    jsr Enqueue
    bra @photo_rows
@photo_done:
    stz photo_dirty
@text:
    lda job_tail
    cmp #JOB_MAX*8
    bcs @done
    lda text_dirty
    ora text_dirty+2
    beq @done
    lda t5
    cmp #BMP_ROW
    bcc @done
    ldx #text_dirty
    jsr LowestRow
    sta t0
    asl a
    asl a
    asl a
    asl a
    sec
    sbc t0
    asl a
    asl a
    asl a
    asl a
    asl a                       ; row * 480
    sta t2
    lsr a
    clc
    adc #VRAM_TEXT
    sta t0
    lda t2
    clc
    adc #.loword(BMP)
    sta t2
    lda #$7E00
    sta t1
    lda #BMP_ROW
    sta t3
    jsr Enqueue
    bra @text
@done:
    rts

; X = address of a 32-bit row mask (rows 0-23) -> A = lowest set row, its bit cleared
LowestRow:
    lda 0,x
    bne @lo
    lda 2,x
    ldy #16
    bra @find
@lo:
    ldy #0
@find:
    sta t6
    lda #1
    sta t7
:   lda t6
    and t7
    bne :+
    asl t7
    iny
    bra :-
:   lda t7
    eor #$FFFF
    cpy #16
    bcs @hi
    and 0,x
    sta 0,x
    tya
    rts
@hi:
    and 2,x
    sta 2,x
    tya
    rts

; A = first row, X = last row (0-23) -> mark those text rows dirty
MarkTextRows:
    stx t6
    tax
@l:
    txa
    cmp #16
    bcs @h
    asl a
    tay
    lda BitTable,y
    ora text_dirty
    sta text_dirty
    bra @n
@h:
    sec
    sbc #16
    asl a
    tay
    lda BitTable,y
    ora text_dirty+2
    sta text_dirty+2
@n:
    cpx t6
    beq @d
    inx
    cpx #24
    bcc @l
@d:
    rts

BitTable:
    .word $0001, $0002, $0004, $0008, $0010, $0020, $0040, $0080
    .word $0100, $0200, $0400, $0800, $1000, $2000, $4000, $8000

ZeroWord: .word 0
FFWord: .word $FFFF

; colours 0-15: BG2 palette 0 (0 backdrop black, 1 text, 2 shadow, 3 grey), palette 1 (5 highlighted
; text, 6 shadow, 7 grey as in palette 0), 8/9 white silhouette body/rim, 10/11 red, 12/13 blue (the bodies
; are drawn with these only where the photo has no translucent-figure colours)
SysPalette:
    .word $0000, $6B7B, $0C42, $4A52
    .word $0000, $3F7F, $0842, $4A52
    .word $6B18, $6F7B, $0C54, $211F
    .word $5505, $558B, $0000, $0000

.include "src/yonaki/text.inc"
.include "src/yonaki/pic.inc"
.include "src/yonaki/vm.inc"
.include "src/yonaki/ui.inc"
.include "src/yonaki/save.inc"
.include "src/yonaki/audio.inc"
.include "data.inc"
