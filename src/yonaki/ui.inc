; ---------------------------------------------------------------- title, menus, chapter cards, endings
.a16
.i16

TITLE_CX = 18                   ; cursor x of the title menu (items 14 px right of it)
TITLE_LINE = 8
MENU_CX = 56                    ; START menu
MENU_LINE = 3

; ---------------------------------------------------------------- generic list menu
; menu_count items at page lines menu_item[i], menu_hlc lines highlighted each, cursor at menu_cx.
; A or START chooses; menu_cancel 1: B cancels, 2: B or START cancels (the START menu closes with START).
; -> A = the chosen item, or $FFFF (cancel), or MENU_IDLE (menu_idle: no button for DEMO_IDLE frames)
MenuLoop:
    jsr MenuShow
    jsr FlushPad
    stz idle_frames
@l:
    jsr WaitFrame
    jsr MenuIdle
    lda pad_rep
    and #PAD_UP
    beq @dn
    lda menu_count
    cmp #2
    bcc @dn
    jsr MenuHide
    lda menu_sel
    bne :+
    lda menu_count
:   dec a
    sta menu_sel
    jsr MenuShow
    jsr SndCursor
    bra @l
@dn:
    lda pad_rep
    and #PAD_DOWN
    beq @a
    lda menu_count
    cmp #2
    bcc @a
    jsr MenuHide
    lda menu_sel
    inc a
    cmp menu_count
    bcc :+
    lda #0
:   sta menu_sel
    jsr MenuShow
    jsr SndCursor
    bra @l
@a:
    lda pad_new
    and #PAD_A
    bne @ok
    lda pad_new
    and #PAD_START
    beq @b
    lda menu_cancel
    cmp #2
    beq @cancel
@ok:
    jsr MenuHide
    jsr SndOk
    lda menu_sel
    rts
@b:
    lda pad_new
    and #PAD_B
    beq @next
    lda menu_cancel
    bne @cancel
@next:
    jmp @l
@cancel:
    jsr MenuHide
    jsr SndCancel
    lda #$FFFF
    rts

; on the title (menu_idle), DEMO_IDLE frames without a button return MENU_IDLE from MenuLoop
MenuIdle:
    lda menu_idle
    beq @r
    lda pad
    beq :+
    stz idle_frames
:   inc idle_frames
    lda idle_frames
    cmp #DEMO_IDLE
    bcc @r
    pla                         ; (MenuLoop's return address is next)
    jsr MenuHide
    lda #MENU_IDLE
@r:
    rts

MenuShow:
    lda menu_sel
    asl a
    tax
    lda menu_item,x
    ldx menu_hlc
    jsr Highlight
    lda #1
    bra MenuCursor
MenuHide:
    jsr ClearHighlight
    lda #0
MenuCursor:
    sta g_col
    lda menu_sel
    asl a
    tax
    lda menu_item,x
    jsr LineY
    lda menu_cx
    sta g_x
    lda #GLYPH_CURSOR
    sta g_glyph
    jsr DrawGlyph
    lda #1
    sta g_col
    rts

; A = string (bank 0), X = page line: drawn at menu_cx + 14 in g_col
MenuText:
    pha
    txa
    jsr LineY
    lda menu_cx
    clc
    adc #14
    sta g_x
    stz g_space
    pla
    jmp PrintRom

; ---------------------------------------------------------------- title
TitleScreen:
    lda #ST_BUSY
    sta ui_state
    lda pic_cur
    cmp #PIC_TITLE
    bne :+
    lda blanked
    bne :+
    jsr ResetScreenState        ; the opening ended on the title picture: it stays
    bra @song
:   lda #2
    jsr FadeOut
    jsr ResetScreenState
    lda #PIC_TITLE
    jsr LoadPic
@song:
    lda #TITLE_SONG
    cmp #$FF
    beq :+
    jsr PlayMusic
:   lda #SND_AMB_OFF
    jsr SndQueue
    lda #$FFFF
    sta amb_cur
    stz menu_sel
    jsr WaitUploads
    lda #TITLE_FADE             ; the picture comes up, then the menu
    jsr FadeIn
    jsr TitleMenuDraw
@menu:
    lda #ST_TITLE
    sta ui_state
    lda #TITLE_CX
    sta menu_cx
    lda #1
    sta menu_hlc
.if DEMO_COUNT
    sta menu_idle               ; the demo after a while without a button
.endif
    stz menu_cancel
    jsr MenuLoop
    stz menu_idle
    cmp #MENU_IDLE
    bne :+
    jmp @demo
:   asl a
    tax
    lda #ST_BUSY
    sta ui_state
    lda menu_kind,x
    bne :+
    jmp @new
:   cmp #2
    bne :+
    jmp @list
:   ; おまけ (no bookmark)
    lda #$FFFF
    sta cur_slot
    jsr StartGame
    lda #.loword(OMAKE_ADDR)
    sta vp
    lda #^OMAKE_ADDR
    sta vp+2
    jsr RunVM
    jmp TitleScreen
@new:
    jsr ShioriScreen
    cmp #$FFFF
    bne :+
    jmp TitleScreen             ; B: the title picture again
:   bit #SHIORI_NEW
    bne @fresh
    bit #SHIORI_CHAPTER
    beq :+
    jmp @chapter
:   sta cur_slot                ; つづきから
    lda #2
    jsr FadeOut
    jsr ResetScreenState
    lda cur_slot
    jsr LoadGame
    beq :+
    jsr RunVM
:   jmp TitleScreen
@chapter:                       ; 各章のはじめから
    and #$00FF
    sta cur_slot
    lda start_chapter
    jsr StartChapter
    jsr RunVM
    jmp TitleScreen
@fresh:
    and #$00FF
    sta cur_slot
@register:
    jsr NameConfirm
    cmp #0
    beq @go                     ; このまま始める
    cmp #1
    bne @new                    ; B: the bookmarks again
    jsr NameEntry
    bcs @register               ; cancelled: the register again
@go:
    jsr StartGame
    lda #.loword(START_ADDR)
    sta vp
    lda #^START_ADDR
    sta vp+2
.if DEBUG_START
    lda debug_vp+2
    beq :+
    sta vp+2
    lda debug_vp
    sta vp
:
.endif
    jsr RunVM
    jmp TitleScreen
@list:
    jsr EndingsList
    jsr ClearPage
    jsr TitleMenuDraw
    jmp @menu
@demo:                          ; the demos in turn (DemoTable: *demo, *demo2 ..)
    lda demo_next
    asl a
    adc demo_next
    tax
    lda DemoTable,x
    sta vp
    lda DemoTable+2,x
    and #$00FF
    sta vp+2
    lda demo_next
    inc a
    cmp #DEMO_COUNT
    bcc :+
    lda #0
:   sta demo_next
    lda #DIM_STORY
    jsr AutoPlay
    lda #SND_FADE
    jsr SndQueue
    lda #$FFFF
    sta music_cur
    jmp TitleScreen

; vp = the opening or the demo, A = its photo's dim (StoryOn): it plays itself until a button (DemoExit) or the
; script stops
AutoPlay:
    pha
    jsr StartGame
    pla
    jsr StoryOn
    lda #1
    sta demo_on
    stz demo_quit
    stz demo_timer
    stz demo_frames
    jsr RunVM
    stz demo_on
    rts

; ---------------------------------------------------------------- the guest register (a new game)
; The names kept from the last time (or the defaults), written over the inn's register (REGISTER_BG):
; このまま始める (A = 0) / 名前を書きなおす (A = 1, the name entry) / B: back (A = $FFFF).
NC_LINE = 8                     ; the first option
NameConfirm:
    lda #ST_BUSY
    sta ui_state
    lda pic_cur                 ; back from the name entry: the register stays
    cmp #PIC_REGISTER
    bne :+
    lda blanked
    bne :+
    jsr ClearPage
    bra @draw
:   lda #2
    jsr FadeOut
    jsr ResetScreenState
    lda #PIC_REGISTER
    jsr LoadPic
@draw:
    lda #2                      ; outlined over the photo
    sta g_col
    stz g_space
    lda #1
    jsr LineY
    lda #TX0+GLYPH_W
    sta g_x
    lda #.loword(Str_register_head)
    jsr PrintRom
    lda #3
    jsr LineY
    lda #TX0+3*GLYPH_W
    sta g_x
    lda #.loword(Str_register_hero)
    jsr PrintRom
    lda #4
    jsr LineY
    lda #TX0+3*GLYPH_W
    sta g_x
    lda #.loword(Str_register_heroine)
    jsr PrintRom
    lda #6
    jsr LineY
    lda #TX0+GLYPH_W
    sta g_x
    lda #.loword(Str_register_ask)
    jsr PrintRom
    lda #TITLE_CX
    sta menu_cx
    lda #2
    sta menu_count
    lda #NC_LINE
    sta menu_item
    inc a
    sta menu_item+2
    lda #.loword(Str_register_go)
    ldx #NC_LINE
    jsr MenuText
    lda #.loword(Str_register_change)
    ldx #NC_LINE+1
    jsr MenuText
    jsr WaitUploads
    lda #2
    jsr FadeIn
    stz menu_sel
    lda #1
    sta menu_hlc
    sta menu_cancel
    lda #ST_WELCOME
    sta ui_state
    jsr MenuLoop
    pha
    lda #ST_BUSY
    sta ui_state
    stz menu_cancel
    pla
    rts

; ---------------------------------------------------------------- name entry (a new game)
; The given names of the hero (主人公) and the heroine (ヒロイン) (1..NAME_MAX glyphs each) typed from
; pages of characters (かな, カナ, 漢字 1-3, NameGrid) over the dimmed register (the family names 結城 and 早瀬
; are fixed and shown grey before them).  Arrows move the cursor (the command row under the grid:
; かな カナ 漢字 けす 決定), A types or runs a command, B deletes (on an empty name: back to the first name, or
; to the title), L / R change the page, START decides.  Carry set: back to the title.
NE_FAMILY_X = TX0 + GLYPH_W + 4 * GLYPH_W + 10       ; the fixed family names (結城, 早瀬), after the cursor and ヒロイン
NE_NAME_X  = NE_FAMILY_X + 2 * GLYPH_W + 6     ; the names (aligned)
NE_GRID    = 3                          ; first page line of the characters
NE_CMDS    = NE_GRID + NAME_ROWS        ; the command line
NE_CELL    = 21                         ; px per character cell (cursor, then the character at +9)
NE_CMD_W   = 44                         ; px per command

NameEntry:
    ldx #18
:   lda names,x
    sta names_old,x
    dex
    dex
    bpl :-
    stz ne_ask
    stz ne_field
    jsr NeRun
    bcc @r
    ldx #18                     ; cancelled: the names as they were
:   lda names_old,x
    sta names,x
    dex
    dex
    bpl :-
    sec
@r: rts

NeRun:
    lda #ST_BUSY
    sta ui_state
    stz ne_page
    stz ne_row
    stz ne_col
    lda #1
    sta menu_dim                ; the picture dimmed under the grid
    jsr NeDrawAll
    jsr WaitUploads
    jsr FlushPad
@loop:
    lda #ST_NAME
    sta ui_state
    jsr WaitFrame
    lda pad_rep
    and #PAD_DIRS
    beq @keys
    jsr NeMove
    bra @loop
@keys:
    lda pad_new
    bit #PAD_A
    beq :+
    jsr NePress
    bcc @loop
    bra @leave
:   bit #PAD_B
    beq :+
    jsr NeBack
    bcc @loop
    bra @leave
:   bit #PAD_START
    beq :+
    jsr NeDecide
    bcc @loop
    bra @leave
:   bit #PAD_L
    beq :+
    lda ne_page
    bne @l1
    lda #NAME_PAGES
@l1:
    dec a
    jsr NePage
    bra @loop
:   bit #PAD_R
    beq @loop
    lda ne_page
    inc a
    cmp #NAME_PAGES
    bcc :+
    lda #0
:   jsr NePage
    jmp @loop
@leave:
    stz menu_dim
    cmp #1                      ; carry set: cancelled
    rts

; the answer of an @ask (src/yonaki/vm.inc OpAsk): one field (names+20) under the question, on the grid of
; the name entry over the dimmed scene.  START or 決定 with something typed ends it; it cannot be left empty.
AskEntry:
    stz names+20
    lda #1
    sta ne_ask
    lda #2
    sta ne_field
    jsr NeRun
    stz ne_ask
    jmp ClearPage

; carry clear: go on; carry set and A = 0: done (names saved), A = 1: cancelled
NeDecide:
    jsr NeLenX
    lda names,x
    bne :+
    jsr SndCancel
    clc
    rts
:   jsr SndOk
    lda ne_ask
    beq :+
    lda #0                      ; an answer: nothing to save
    sec
    rts
:   lda ne_field
    bne :+
    lda #1
    sta ne_field
    jsr NeFieldMark
    clc
    rts
:   lda #ST_BUSY
    sta ui_state
    jsr SaveGlobal
    lda #0
    sec
    rts

NeBack:
    jsr NeLenX
    lda names,x
    beq :+
    jsr NeDelete
    clc
    rts
:   jsr SndCancel
    lda ne_ask
    beq :+
    clc                         ; an answer cannot be left
    rts
:   lda ne_field
    beq :+
    stz ne_field
    jsr NeFieldMark
    clc
    rts
:   lda #1
    sec
    rts

; A pressed on the cursor
NePress:
    lda ne_row
    cmp #NAME_ROWS
    bcs @cmd
    jsr NeCell
    cmp #$FFFF
    beq @no
    sta ne_g
    jsr NeLenX
    lda names,x
    cmp #NAME_MAX
    bcs @no
    jsr NeType
    jsr SndOk
    clc
    rts
@no:
    jsr SndCancel
    clc
    rts
@cmd:
    lda ne_col
    cmp #3
    bcc @page
    beq @del
    jmp NeDecide
@del:
    jsr NeLenX
    lda names,x
    beq @no
    jsr NeDelete
    clc
    rts
@page:
    cmp #2
    bcc @go
    lda ne_page                 ; 漢字: the first kanji page, then the next one
    inc a
    cmp #3
    bcc @k
    cmp #NAME_PAGES
    bcc @go
@k:
    lda #2
@go:
    jsr NePage
    jsr SndOk
    clc
    rts

; X = offset of the current name in names
NeLenX:
    lda ne_field                ; * 10: 0 主人公, 10 ヒロイン, 20 the answer of an @ask
    asl a
    asl a
    adc ne_field
    asl a
    tax
    rts

; glyph ne_g at the end of the current name
NeType:
    jsr NeLenX
    lda names,x
    sta ne_i                      ; position
    inc a
    sta names,x
    txa
    clc
    adc ne_i
    adc ne_i
    tax
    lda ne_g
    sta names+2,x
    lda ne_i
    jsr NeSlotXY
    lda #GLYPH_BLANK_NAME
    sta g_glyph
    stz g_col
    jsr DrawGlyph
    lda ne_i
    jsr NeSlotXY
    lda ne_g
    sta g_glyph
    lda #1
    sta g_col
    jmp DrawGlyph

; the last glyph of the current name off
NeDelete:
    jsr NeLenX
    lda names,x
    dec a
    sta names,x
    sta ne_i
    txa
    clc
    adc ne_i
    adc ne_i
    tax
    lda names+2,x
    sta g_glyph
    lda ne_i
    jsr NeSlotXY
    stz g_col
    jsr DrawGlyph
    lda ne_i
    jsr NeSlotXY
    lda #GLYPH_BLANK_NAME
    sta g_glyph
    lda #1
    sta g_col
    jsr DrawGlyph
    jmp SndCancel

; A = position in the current name -> g_x, g_y
NeSlotXY:
    asl a
    asl a
    sta t0
    asl a
    clc
    adc t0                      ; * 12
    adc #NE_NAME_X
    sta g_x
    lda ne_field
    jmp LineY

; the cell under the cursor -> A = glyph ($FFFF none)
NeCell:
    lda ne_page
    asl a
    asl a
    asl a
    asl a
    sta t0                      ; page * 16
    asl a
    asl a
    clc
    adc t0                      ; page * 80
    sta t0
    lda ne_row
    asl a
    sta t1                      ; row * 2
    asl a
    asl a
    adc t1                      ; row * 10
    adc ne_col
    adc t0
    asl a
    tax
    lda NameGrid,x
    rts

; arrows (pad_rep in A)
NeMove:
    pha
    jsr NeCursorOff
    pla
    bit #PAD_UP
    beq :+
    lda ne_row
    bne @up
    lda #NAME_ROWS+1
@up:
    dec a
    jsr NeRow
    bra @done
:   bit #PAD_DOWN
    beq :+
    lda ne_row
    inc a
    cmp #NAME_ROWS+1
    bcc @dn
    lda #0
@dn:
    jsr NeRow
    bra @done
:   pha
    lda #NAME_COLS
    ldx ne_row
    cpx #NAME_ROWS
    bcc :+
    lda #5
:   sta t0                      ; columns in this row
    pla
    bit #PAD_LEFT
    beq :+
    lda ne_col
    bne @left
    lda t0
@left:
    dec a
    sta ne_col
    bra @done
:   bit #PAD_RIGHT
    beq @done
    lda ne_col
    inc a
    cmp t0
    bcc :+
    lda #0
:   sta ne_col
@done:
    jsr SndCursor
    jmp NeCursorOn

; A = new row: the column follows between the characters and the commands
NeRow:
    ldx ne_row
    sta ne_row
    cmp #NAME_ROWS
    bcc @grid
    cpx #NAME_ROWS
    bcs @same
    lda ne_col                  ; into the commands
    lsr a
    cmp #5
    bcc :+
    lda #4
:   sta ne_col
@same:
    rts
@grid:
    cpx #NAME_ROWS
    bcc @same
    lda ne_col                  ; out of the commands
    asl a
    sta ne_col
    rts

NeCursorOff:
    stz g_col
    bra NeCursor
NeCursorOn:
    lda #1
    sta g_col
NeCursor:
    lda ne_row
    cmp #NAME_ROWS
    bcs @cmd
    lda ne_col
    jsr NeCellX
    bra @x
@cmd:
    lda ne_col
    asl a
    tax
    lda NeCmdX,x
    sec
    sbc #TX0
@x:
    clc
    adc #TX0
    sta g_x
    lda ne_row
    clc
    adc #NE_GRID
    jsr LineY
    lda #GLYPH_CURSOR
    sta g_glyph
    jsr DrawGlyph
    lda #1
    sta g_col
    rts

; A = column -> A = column * NE_CELL
NeCellX:
    sta t0
    asl a
    asl a
    sta t1                      ; * 4
    asl a
    asl a
    clc
    adc t1                      ; * 20
    adc t0                      ; * 21
    rts

NeCmdX: .word TX0, TX0 + NE_CMD_W, TX0 + 2 * NE_CMD_W, TX0 + 3 * NE_CMD_W, TX0 + 4 * NE_CMD_W

; the current name's line highlighted
NeFieldMark:
    jsr ClearHighlight
    lda ne_field
    ldx #1
    jmp Highlight

; A = page: the characters drawn again
NePage:
    sta ne_page
    lda #ST_BUSY
    sta ui_state
NeDrawAll:
    jsr ClearPage
    lda ne_ask
    beq :+
    jmp NeDrawAsk
:   lda #1
    sta g_col
    stz g_space
    lda #0
    jsr LineY
    lda #TX0+GLYPH_W
    sta g_x
    lda #.loword(Str_name_hero)
    jsr PrintRom
    lda #1
    jsr LineY
    lda #TX0+GLYPH_W
    sta g_x
    lda #.loword(Str_name_heroine)
    jsr PrintRom
    lda #3                      ; grey: the fixed family names
    sta g_col
    lda #0
    jsr LineY
    lda #NE_FAMILY_X
    sta g_x
    lda #.loword(Str_name_hero_family)
    jsr PrintRom
    lda #1
    jsr LineY
    lda #NE_FAMILY_X
    sta g_x
    lda #.loword(Str_name_heroine_family)
    jsr PrintRom
    lda #1
    sta g_col
    ; the names
    lda ne_field
    pha
    stz ne_field
    jsr NeDrawName
    lda #1
    sta ne_field
    jsr NeDrawName
    pla
    sta ne_field
    lda #2
    jsr LineY
    lda #TX0+GLYPH_W
    sta g_x
    lda #3
    sta g_col
    lda #.loword(Str_name_hint)
    jsr PrintRom
    lda #1
    sta g_col
NeDrawGrid:                     ; the characters
    lda ne_row
    pha
    lda ne_col
    pha
    stz ne_row
@row:
    stz ne_col
@cell:
    jsr NeCell
    cmp #$FFFF
    beq :+
    sta g_glyph
    lda ne_col
    jsr NeCellX
    clc
    adc #TX0+9
    sta g_x
    lda ne_row
    clc
    adc #NE_GRID
    jsr LineY
    jsr DrawGlyph
:   inc ne_col
    lda ne_col
    cmp #NAME_COLS
    bcc @cell
    inc ne_row
    lda ne_row
    cmp #NAME_ROWS
    bcc @row
    pla
    sta ne_col
    pla
    sta ne_row
    ; the commands
    ldx #0
@cmd:
    phx
    lda #NE_CMDS
    jsr LineY
    lda NeCmdX,x
    clc
    adc #12
    sta g_x
    lda NameCmds,x
    jsr PrintRom
    plx
    inx
    inx
    cpx #10
    bne @cmd
    jsr NeFieldMark
    jmp NeCursorOn

; the question of an @ask (line 0), a hint (1) and the answer typed so far (2), then the grid
NeDrawAsk:
    lda #1
    sta g_col
    stz g_space
    lda #0
    jsr LineY
    lda #TX0
    sta g_x
    lda ask_prompt
    sta p0
    lda ask_prompt+2
    sta p0+2
    jsr PrintStr
    lda #3
    sta g_col
    lda #1
    jsr LineY
    lda #TX0+GLYPH_W
    sta g_x
    lda #.loword(Str_ask_hint)
    jsr PrintRom
    lda #1
    sta g_col
    lda #2
    jsr LineY
    lda #TX0+GLYPH_W
    sta g_x
    lda #.loword(Str_ask_label)
    jsr PrintRom
    jsr NeDrawName
    jmp NeDrawGrid

; the name of field ne_field (its glyphs, ＿ for the free places)
NeDrawName:
    jsr NeLenX
    stz ne_i
:   lda ne_i
    jsr NeSlotXY
    jsr NeLenX
    lda ne_i
    cmp names,x
    lda #GLYPH_BLANK_NAME
    bcs :+
    txa
    clc
    adc ne_i
    adc ne_i
    tax
    lda names+2,x
:   sta g_glyph
    jsr DrawGlyph
    inc ne_i
    lda ne_i
    cmp #NAME_MAX
    bcc :--
    rts

; the title menu: はじめる (the bookmarks) / 結末の一覧 / おまけ (unlocked)
TitleMenuDraw:
    lda #ST_BUSY
    sta ui_state
    jsr ClearPage
    stz menu_dim
    lda #TITLE_CX
    sta menu_cx
    stz menu_count
    lda #0
    ldx #.loword(Str_new)
    jsr @item
    lda #2
    ldx #.loword(Str_endings)
    jsr @item
    lda #OMAKE_ADDR & $FFFF
    ora #OMAKE_ADDR >> 16
    beq :+
    jsr EndingsSeen
    cmp #OMAKE_ENDINGS
    bcc :+
    lda #3
    ldx #.loword(Str_omake)
    jsr @item
:   lda menu_sel
    cmp menu_count
    bcc :+
    stz menu_sel
:   rts
@item:
    sta t0
    lda menu_count
    asl a
    tay
    lda t0
    sta menu_kind,y
    lda menu_count
    clc
    adc #TITLE_LINE
    sta menu_item,y
    lda #1
    sta g_col
    phx
    lda menu_item,y
    tax
    pla
    jsr MenuText
    lda #1
    sta g_col
    inc menu_count
    rts

; new game / omake: no flags, no picture, no music
StartGame:
    lda #2
    jsr FadeOut
    jsr ResetScreenState
    ldx #62
:   stz lflags,x
    dex
    dex
    bpl :-
    lda #SND_FADE
    jsr SndQueue
    lda #$FFFF
    sta music_cur
    sta chapter_cur
    lda #0
    jsr SelectPic
    lda #DIM_STORY
; A = the photo's dim in the story (0 in the opening): the story starts at it, with no step down after a fade-in
StoryOn:
    sta story_dim
    sta dim_cur
    lda #1
    sta story_active
    rts

ResetScreenState:
    stz story_active
    stz spot_on
    stz dark_on
    stz ripple_on
    stz anim_left
    stz anim_part
    stz glimpse_on
    stz stain_cur
    stz stain_rate
    stz menu_dim
    stz mosaic
    stz add_level
    stz shake
    stz reg_c1
    stz dim_cur
    stz redraw
    lda #3
    sta reg_tm
    jsr ClearPage
    jsr ClearSlots
    stz sil_dirty
    jmp ClearSilSpans

; A = number of endings seen
EndingsSeen:
    stz t0
    ldx #0
:   txa
    phx
    ldx #gendings
    jsr BitTest
    plx
    clc
    adc t0
    sta t0
    inx
    cpx #ENDING_COUNT
    bne :-
    lda t0
    rts

; ---------------------------------------------------------------- endings list
EndingsList:
    lda #ST_ENDLIST
    sta ui_state
    lda #1
    sta menu_dim
    stz list_page
@draw:
    lda #ST_BUSY
    sta ui_state
    jsr ClearPage
    lda #1
    sta g_col
    stz g_space
    lda #0
    jsr LineY
    lda #TX0
    sta g_x
    lda #.loword(Str_endings)
    jsr PrintRom
    lda #176
    sta g_x
    jsr EndingsSeen
    jsr PutNum
    lda SlashCode
    and #$00FF
    sec
    sbc #$10
    jsr PutGlyph
    lda #ENDING_COUNT
    jsr PutNum
    ; ten per page
    lda list_page
    asl a
    sta t0
    asl a
    asl a
    clc
    adc t0                      ; page * 10
    sta list_first
    stz list_k
@item:
    lda list_first
    clc
    adc list_k
    cmp #ENDING_COUNT
    bcs @hint
    sta list_i
    lda list_k
    inc a                       ; lines 1-10 (0 the heading, 11 the hint)
    jsr LineY
    lda #TX0+6
    sta g_x
    lda #1
    sta g_col
    lda list_i
    inc a
    jsr PutNum2
    lda g_x
    clc
    adc #8
    sta g_x
    lda list_i
    ldx #gendings
    jsr BitTest
    beq @unseen
    lda list_i
    asl a
    asl a
    asl a
    tax
    lda EndingTable,x
    jsr PrintRom
    bra @nextk
@unseen:
    lda #3
    sta g_col
    lda #.loword(Str_unknown)
    jsr PrintRom
@nextk:
    inc list_k
    lda list_k
    cmp #10
    bcc @item
@hint:
    lda #ENDING_COUNT
    cmp #11
    bcc @wait
    lda #3
    sta g_col
    lda #11
    jsr LineY
    lda #.loword(Str_list_hint)
    jsr PrintCentered
@wait:
    lda #ST_ENDLIST
    sta ui_state
    jsr WaitFrame
    lda pad_new
    and #PAD_B|PAD_A|PAD_START
    bne @out
    lda #ENDING_COUNT
    cmp #11
    bcc @wait
    lda pad_new
    and #PAD_LEFT|PAD_RIGHT
    beq @wait
    lda list_page
    eor #1
    sta list_page
    lda list_page
    asl a
    sta t0
    asl a
    asl a
    clc
    adc t0
    cmp #ENDING_COUNT
    bcc :+
    stz list_page
:   jsr SndCursor
    jmp @draw
@out:
    jsr SndCancel
    stz menu_dim
    lda #1
    sta g_col
    rts

; ---------------------------------------------------------------- START menu
; Called from a paragraph wait or a choice.  The page is kept in BMPSAVE and restored.
OpenMenu:
    ; context of the caller
    lda p0
    pha
    lda p0+2
    pha
    lda g_x
    pha
    lda g_y
    pha
    lda page_line
    sta saved_line
    lda hl_line
    sta saved_hl
    lda hl_count
    sta saved_hlc
    lda last_text
    pha
    lda mark_on
    pha
    lda ui_state
    pha
    lda #ST_BUSY
    sta ui_state
    jsr SndOk
    jsr ClearHighlight
    jsr BackupBitmap
    lda #1
    sta menu_dim
    stz menu_sel
@draw:
    jsr MenuDraw
@loop:
    lda #ST_MENU
    sta ui_state
    lda #MENU_CX
    sta menu_cx
    lda #1
    sta menu_hlc
    lda #2                      ; START closes the menu
    sta menu_cancel
    jsr MenuLoop
    cmp #$FFFF
    beq @close
    cmp #0
    bne @title
    lda speed
    inc a
    and #3
    sta speed
    jsr SaveGlobal
    bra @draw
@title:
    cmp #1
    bne @close
    jsr Confirm
    beq @draw
    ; to the title
    lda #SND_FADE
    jsr SndQueue
    lda #$FFFF
    sta music_cur
    lda #2
    jsr FadeOut
    stz menu_dim
    jmp VmExit
@close:
    jsr RestoreBitmap
    stz menu_dim
    lda saved_line
    sta page_line
    lda saved_hl
    cmp #$FFFF
    beq :+
    ldx saved_hlc
    jsr HighlightRows
:   pla
    sta ui_state
    pla
    sta mark_on
    pla
    sta last_text
    pla
    sta g_y
    pla
    sta g_x
    pla
    sta p0+2
    pla
    sta p0
    rts

MenuDraw:
    lda #ST_BUSY
    sta ui_state
    jsr ClearPage
    lda #1
    sta g_col
    lda #MENU_CX
    sta menu_cx
    lda #3
    sta menu_count
    ldx #0
:   txa
    lsr a
    clc
    adc #MENU_LINE
    sta menu_item,x
    inx
    inx
    cpx #6
    bne :-
    lda #.loword(Str_menu_speed)
    ldx #MENU_LINE
    jsr MenuText
    lda #MENU_CX+14+108
    sta g_x
    lda speed
    asl a
    tax
    lda SpeedTable,x
    jsr PrintRom
    lda #.loword(Str_menu_title)
    ldx #MENU_LINE+1
    jsr MenuText
    lda #.loword(Str_menu_back)
    ldx #MENU_LINE+2
    jsr MenuText
    rts

; タイトルにもどりますか  はい / いいえ -> A = 1 yes (Z clear), 0 no
Confirm:
    lda menu_sel
    pha
    jsr ClearPage
    lda #ST_CONFIRM
    sta ui_state
    lda #4
    jsr LineY
    lda #.loword(Str_title_confirm)
    jsr PrintCentered
    lda #96
    sta menu_cx
    lda #2
    sta menu_count
    lda #6
    sta menu_item
    lda #7
    sta menu_item+2
    lda #.loword(Str_yes)
    ldx #6
    jsr MenuText
    lda #.loword(Str_no)
    ldx #7
    jsr MenuText
    lda #1
    sta menu_sel
    jsr MenuLoop
    tax
    pla
    sta menu_sel
    lda #0
    cpx #0
    bne :+
    lda #1
:   cmp #0
    rts

; ---------------------------------------------------------------- the bookmarks (はじめる)
; The three bookmarks on the desk (PIC_SHIORI); a light (SpotMove) on the one under the cursor, its name and the
; chapter it holds under them.  ←→ (or ↑↓) choose, A / START take it, B back.  An empty one starts a new game; one
; in use asks つづきから / はじめから.  -> A = slot (continue), slot | SHIORI_NEW (a new game), $FFFF (back).
; The light stays on until the next screen fades out (ResetScreenState).
SHIORI_NEW = $0100
SHIORI_CHAPTER = $0200          ; 各章のはじめから (start_chapter)
PAGE_LAST = 11                  ; the last line of the page
SHIORI_LINE = 9                 ; the name; the chapter (or the options) under it
ShioriScreen:
    lda #ST_BUSY
    sta ui_state
    lda #2
    jsr FadeOut
    jsr ResetScreenState
    lda #PIC_SHIORI
    jsr LoadPic
    ldx #4
:   phx
    txa
    lsr a
    jsr ValidateSlot
    plx
    sta slot_valid,x
    dex
    dex
    bpl :-
    lda cur_slot                ; the bookmark of the last play first
    cmp #3
    bcc :+
    lda #0
:   sta slot_k
    asl a
    asl a
    tax
    lda ShioriWin,x
    sta win_l
    lda ShioriWin+2,x
    sta win_r
    lda #1
    sta spot_on
    jsr ShioriInfo
    jsr WaitUploads
    lda #2
    jsr FadeIn
@pick:
    lda #ST_SLOTS
    sta ui_state
    jsr FlushPad
@loop:
    jsr WaitFrame
    lda pad_rep
    and #PAD_LEFT|PAD_UP
    beq :+
    lda slot_k
    bne @prev
    lda #3
@prev:
    dec a
    bra @move
:   lda pad_rep
    and #PAD_RIGHT|PAD_DOWN
    beq @keys
    lda slot_k
    inc a
    cmp #3
    bcc @move
    lda #0
@move:
    sta slot_k
    jsr SndCursor
    jsr ShioriInfo
    bra @pick
@keys:
    lda pad_new
    and #PAD_A|PAD_START
    bne @take
    lda pad_new
    and #PAD_B
    beq @loop
    jsr SndCancel
    lda #$FFFF
    rts
@take:
    jsr SndOk
    lda slot_k
    jsr LoadChapters            ; (its chapters: 各章のはじめから, and kept by the play)
    lda slot_k
    asl a
    tax
    lda slot_valid,x
    bne @used
@new:
    lda slot_k
    ora #SHIORI_NEW
    rts
@used:                          ; つづきから / 各章のはじめから / はじめから under its name
    lda #ST_BUSY
    sta ui_state
    stz menu_count
    lda slot_k
    jsr ValidateSlot
    lda save_buf+10             ; read through (3): nothing to go on with
    cmp #3
    beq :+
    lda #0
    jsr @option
:   lda chap_buf+CHAP_DONE      ; a play of it has reached an ending
    beq :+
    lda #1
    jsr @option
:   lda #2
    jsr @option
    lda #PAGE_LAST              ; the name, the options under it down to the last line
    sec
    sbc menu_count
    cmp #SHIORI_LINE
    bcc :+
    lda #SHIORI_LINE
:   pha
    jsr ShioriNameAt
    lda 1,s
    jsr ShioriCount
    lda #SHIORI_X
    sta menu_cx
    lda #1
    sta g_col
    ldx #0
:   lda 1,s
    inc a
    sta 1,s
    sta menu_item,x
    phx
    lda menu_kind,x
    asl a
    tay
    lda ShioriOptions,y
    pha
    lda menu_item,x
    tax
    pla
    jsr MenuText
    plx
    inx
    inx
    txa
    lsr a
    cmp menu_count
    bcc :-
    pla
    stz menu_sel
    lda #1
    sta menu_hlc
    sta menu_cancel
    lda #ST_RESUME
    sta ui_state
    jsr MenuLoop
    cmp #$FFFF
    bne :+
    jsr ShioriInfo              ; B: choose again
    jmp @pick
:   asl a
    tax
    lda menu_kind,x
    beq @go
    cmp #2
    bne :+
    jmp @new
:   jsr ShioriChapters
    cmp #$FFFF
    bne :+
    jmp @used                   ; B: the options again
:   sta start_chapter
    lda slot_k
    ora #SHIORI_CHAPTER
    rts
@go:
    lda slot_k
    rts
@option:                        ; A = 0 つづきから, 1 各章のはじめから, 2 はじめから
    pha
    lda menu_count
    asl a
    tax
    pla
    sta menu_kind,x
    inc menu_count
    rts
ShioriOptions: .word Str_slot_go, Str_slot_chapters, Str_slot_new
SHIORI_X = 78                   ; the cursor of つづきから / はじめから

; 各章のはじめから: the chapters the bookmark has reached (chap_buf), in their order -> A = the chapter, or $FFFF (B)
ShioriChapters:
    lda #ST_BUSY
    sta ui_state
    jsr ClearPage
    lda #CHAPTERS_CX
    sta menu_cx
    lda #1
    sta g_col
    stz g_space
    stz menu_count
    ldx #0                      ; the chapter
@c: jsr ChapterBit
    and chap_buf+CHAP_MASK
    beq @next
    txa                         ; (one it can be started again from)
    asl a
    stx t2
    adc t2
    tay
    lda ChapterStarts+2,y
    and #$00FF
    beq @next
    phx
    lda menu_count
    asl a
    tay
    txa
    sta menu_kind,y
    lda menu_count
    clc
    adc #CHAPTERS_LINE
    sta menu_item,y
    txa
    asl a
    asl a
    tay
    lda ChapterTable+2,y
    pha
    lda ChapterTable,y
    pha
    lda menu_count
    clc
    adc #CHAPTERS_LINE
    tax
    pla
    jsr MenuText                ; 第一章
    lda menu_cx
    clc
    adc #14+CHAPTERS_DX
    sta g_x
    pla
    jsr PrintRom                ; 最後の客
    inc menu_count
    plx
@next:
    inx
    cpx #CHAPTER_COUNT
    bcc @c
    stz menu_sel
    lda #1
    sta menu_hlc
    sta menu_cancel
    lda #ST_CHAPTERS
    sta ui_state
    jsr MenuLoop
    cmp #$FFFF
    beq @r
    asl a
    tax
    lda menu_kind,x
@r: rts
CHAPTERS_CX = 34                ; the cursor of the chapters
CHAPTERS_LINE = 2
CHAPTERS_DX = 60                ; the chapter's name after 第一章

; the name of bookmark slot_k and what it holds
ShioriInfo:
    lda #ST_BUSY
    sta ui_state
    jsr ShioriName
    lda #SHIORI_LINE+1
    jsr LineY
    lda slot_k
    asl a
    tax
    lda slot_valid,x
    bne :+
    lda #3
    sta g_col
    lda #.loword(Str_slot_empty)
    jsr PrintCentered
    lda #1
    sta g_col
    rts
:   lda slot_k
    jsr LoadChapters
    lda #SHIORI_LINE
    jsr ShioriCount
    lda #SHIORI_LINE+1
    jsr LineY
    lda #2
    sta g_col
    lda slot_k
    jsr ValidateSlot            ; (its chapter)
    lda save_buf+BOOKMARK_CHAPTER
    cmp #CHAPTER_COUNT
    bcc :+
    lda #.loword(Str_notitle)
    jsr PrintCentered
    bra @done
:   asl a
    asl a
    tax
    lda ChapterTable+2,x
    pha
    lda ChapterTable,x
    plx
    ldy #12
    jsr PrintPair
@done:
    lda #1
    sta g_col
    rts

; A = the line of the bookmark's name: how many times its plays have reached an ending (chap_buf), right of it
; ("1回"), as the bookmarks of SFC Kamaitachi no Yoru show
ShioriCount:
    ldx chap_buf+CHAP_DONE
    beq @r
    jsr LineY
    lda #2
    sta g_col
    lda #SHIORI_COUNT_X
    sta g_x
    lda chap_buf+CHAP_DONE
    cmp #100
    bcc :+
    lda #99
:   jsr PutNum
    lda #.loword(Str_slot_times)
    jsr PrintRom
    lda #1
    sta g_col
@r: rts
SHIORI_COUNT_X = 168

ShioriName:
    lda #SHIORI_LINE
; A = the line
ShioriNameAt:
    pha
    jsr ClearPage
    lda #2                      ; outlined over the photo
    sta g_col
    stz g_space
    pla
    jsr LineY
    lda slot_k
    asl a
    tax
    lda SlotNames,x
    jsr PrintCentered
    lda #1
    sta g_col
    rts

; A, X = strings (bank 0) with Y px between them, centred on the line at g_y
PrintPair:
    phy
    phx
    pha
    sta p0
    lda #^Str_new
    sta p0+2
    jsr StrWidth
    pha                         ; 1,s width of the first, 3,s first, 5,s second, 7,s gap
    lda 5,s
    sta p0
    jsr StrWidth
    clc
    adc 1,s
    adc 7,s
    sta 1,s
    lda #240
    sec
    sbc 1,s
    lsr a
    sta g_x
    pla
    pla
    jsr PrintRom
    pla
    tax
    pla
    clc
    adc g_x
    sta g_x
    txa
    jmp PrintRom

; ---------------------------------------------------------------- the bitmap under the menu
; in 8 slices of 1440 bytes (MVN: 7 cycles a byte), a frame each
BackupBitmap:
    ldx #.loword(BMP)
    ldy #.loword(BMPSAVE)
    bra CopyBitmap
RestoreBitmap:
    ldx #.loword(BMPSAVE)
    ldy #.loword(BMP)
    jsr CopyBitmap
    lda #$FFFF
    sta text_dirty
    lda #$00FF
    sta text_dirty+2
    rts
CopyBitmap:
    lda #8
    sta t7
@l:
    phx
    phy
    jsr PacedWait
    ply
    plx
    phb
    lda #BMP_SIZE/8-1
    mvn #$7E, #$7E              ; X, Y advance by the slice
    plb
    dec t7
    bne @l
    rts

; ---------------------------------------------------------------- ending
; A = ending index: record it, 終 and the ending's name over the darkened picture, A -> title
EndingScreen:
    stz story_active
    sta end_index
    inc a
    sta endings_reached
    lda end_index
    jsr RecordEnding
    lda #ST_ENDING
    sta ui_state
    jsr ClearPage
    jsr EnsureVisible
    lda #1
    sta menu_dim
    lda #40
    jsr WaitFrames
    lda #(BMP_COLS-OWARI_W)/2
    sta t0
    lda #6
    sta t1
    jsr BlitOwari
    lda #1
    sta g_col
    lda #2
    sta g_space
    lda #6*8+OWARI_H*8+14
    sta g_y
    lda end_index
    asl a
    asl a
    asl a
    tax
    lda EndingTable,x
    jsr PrintCentered
    stz g_space
    lda #3
    sta g_col
    lda #6*8+OWARI_H*8+40
    sta g_y
    lda end_index
    asl a
    asl a
    asl a
    tax
    lda EndingTable+2,x
    asl a
    tax
    lda KindNames,x
    jsr PrintCentered
    lda #1
    sta g_col
    lda #90
    jsr WaitFrames
    ldx #WAIT_ENDING
    jsr WaitEvent
    lda #SND_FADE
    jsr SndQueue
    lda #$FFFF
    sta music_cur
    lda #3
    jsr FadeOut
    stz menu_dim
    rts
