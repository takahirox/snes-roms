; ---------------------------------------------------------------- effects, pictures, silhouettes
.a16
.i16

; Once per frame (WaitFrame): the dim, colour addition, shake, ripple or toll, rain, the picture's animation,
; mosaic and brightness -> shadows.
; The photo keeps its own brightness; only the menu, @fx dark and R held dim it.
Tick:
    inc blink
    lda #3
    sta reg_tm
    stz reg_cgwsel
    lda spot_on
    beq :+
    jsr SpotMove
    lda #DIM_SPOT
    bra @dark
:   lda menu_dim
    beq @story
    lda #DIM_MENU
    bra @dark
@story:
    lda story_active
    beq @dark
    ; story: L held hides the text (the photo and figures alone), R held dims the photo for reading
    lda pad
    bit #PAD_L
    beq :+
    ldx #1
    stx reg_tm
:   bit #PAD_R
    beq @plain
    lda #DIM_READ
    bra @dark
@plain:
    lda #0
@dark:
    ldx dark_on
    beq :+
    lda #31
:   sta t0
    ldx #1
    lda dim_cur
    cmp t0
    bcc @step
    ldx #3
@step:
    stx t1
    lda dim_cur
    cmp t0
    beq @dimdone
    bcs @down
    clc
    adc t1
    cmp t0
    bcc :+
    lda t0
:   sta dim_cur
    bra @dimdone
@down:
    sec
    sbc t1
    bmi :+
    cmp t0
    bcs :++
:   lda t0
:   sta dim_cur
@dimdone:
    ; colour math
    lda add_level
    beq @nodd
    sta t0
    sta t1
    lda add_red
    beq :+
    lda t0
    lsr a
    lsr a
    lsr a
    sta t1
:   lda #$3F                    ; add, every layer and the backdrop
    sta reg_cgadsub
    lda t0
    ora #$20
    sta reg_col_r
    lda t1
    ora #$40
    sta reg_col_g
    lda t1
    ora #$80
    sta reg_col_b
    lda add_level
    sec
    sbc add_decay
    bpl :+
    lda #0
:   sta add_level
    bra @shake
@nodd:
    lda dim_cur
    beq @nomath
    lda #$81                    ; subtract, BG1 only
    sta reg_cgadsub
    lda dim_cur
    ora #$20
    sta reg_col_r
    lda dim_cur
    ora #$40
    sta reg_col_g
    lda dim_cur
    ora #$80
    sta reg_col_b
    bra @shake
@nomath:
    stz reg_cgadsub
@shake:
    lda shake
    beq @noshake
    dec shake
    and #7
    asl a
    tax
    lda ShakeX,x
    and #$03FF
    sta reg_hofs
    lda ShakeY,x
    clc
    adc #$03FF
    and #$03FF
    sta reg_vofs
    bra @ripple
@noshake:
    stz reg_hofs
    lda #$03FF
    sta reg_vofs
@ripple:
    lda wave_left               ; the bell's toll (@fx wave) before the ripple: a table a frame
    beq @rip
    dec wave_left
    lda wave_ptr
    sta reg_hdma_src
    clc
    adc #WAVE_STRIDE
    sta wave_ptr
    lda wave_ptr+2
    sta reg_hdma_bank
    lda #1
    sta reg_hdma
    bra @fx
@rip:
    lda #^RippleTable
    sta reg_hdma_bank
    lda ripple_on
    sta reg_hdma
    beq @fx
    lda ripple_phase
    inc a
    and #63
    sta ripple_phase
    lsr a
    sta t0
    asl a
    clc
    adc t0
    clc
    adc #.loword(RippleTable)
    sta reg_hdma_src
@fx:
    jsr RainTick
    jsr AnimTick
@mosaic:
    lda mosaic
    beq :+
    asl a
    asl a
    asl a
    asl a
    ora #1
:   sta reg_mosaic
    lda bright
    ldx blanked
    beq :+
    lda #$80
:   sta inidisp
    rts

; ShioriScreen: the light (window 1, no colour math inside it) slides to the bookmark slot_k.  The window is
; set by HDMA (channel 6, spot_hdma) on the lines of the bookmarks only, so the text under them stays dim.
SPOT_TOP = 18                   ; screen lines above the light (photo line 2), then SPOT_LINES lit
SPOT_LINES = 140
SpotMove:
    lda #$20
    sta reg_cgwsel
    lda slot_k
    asl a
    asl a
    tax
    lda ShioriWin,x
    ldy #win_l
    jsr @edge
    lda ShioriWin+2,x
    ldy #win_r
    jsr @edge
    sep #$20
    .a8
    lda #SPOT_TOP
    sta spot_hdma
    lda #127
    sta spot_hdma+3
    lda #SPOT_LINES-127
    sta spot_hdma+6
    lda #1
    sta spot_hdma+9
    lda #$FF                    ; left > right: no window
    sta spot_hdma+1
    sta spot_hdma+10
    stz spot_hdma+2
    stz spot_hdma+11
    stz spot_hdma+12            ; the end
    lda win_l
    sta spot_hdma+4
    sta spot_hdma+7
    lda win_r
    sta spot_hdma+5
    sta spot_hdma+8
    rep #$20
    .a16
    rts
@edge:                          ; A = target, Y = the edge (a word in bank 0)
    sec
    sbc a:0,y
    beq @r
    bmi @left
    cmp #SPOT_STEP
    bcc :+
    lda #SPOT_STEP
:   bra @add
@left:
    cmp #.loword(-SPOT_STEP)
    bcs @add
    lda #.loword(-SPOT_STEP)
@add:
    clc
    adc a:0,y
    sta a:0,y
@r: rts

; ---------------------------------------------------------------- the opening's rain and animations
; Rain (@fx rain on): the 2bpp streak pattern (RainTilesAddr, RAIN_COLS x RAIN_ROWS tiles) in the first tiles of the
; text bitmap, the BG2 map repeating it in palette 1 (CGRAM 5-7: RainPal at rain_lvl, coming up a level every
; other frame), BG2 scrolled RAIN_DX right and RAIN_DY down a frame in 1/16 px (rain_x, rain_y).  RainStop gives
; the text layer back.
RAIN_TILES = RAIN_COLS * RAIN_ROWS
RAIN_TEXT_ROWS = (RAIN_TILES + 29) / 30
RainTick:
    lda rain_on
    bne :+
    stz reg_bg2h
    lda #$03FF
    sta reg_bg2v
    rts
:   lda rain_x
    sec
    sbc #RAIN_DX
    sta rain_x
    lsr a
    lsr a
    lsr a
    lsr a
    and #$03FF
    sta reg_bg2h
    lda rain_y
    sec
    sbc #RAIN_DY
    sta rain_y
    lsr a
    lsr a
    lsr a
    lsr a
    and #$03FF
    sta reg_bg2v
    lda text_dirty              ; the colours come up once the pattern's tiles are all up
    bne @r
    lda blink
    and #1
    bne @r
    lda rain_lvl
    cmp #15
    beq @r
    inc a
    sta rain_lvl
    asl a
    sta t0
    asl a
    adc t0                      ; * 6
    tax
    lda RainPal,x
    sta ui_pal+10
    lda RainPal+2,x
    sta ui_pal+12
    lda RainPal+4,x
    sta ui_pal+14
    lda #1
    sta ui_dirty
@r: rts

RainStart:
    lda rain_on
    beq :+
    rts
:   stz ui_pal+10               ; level 0 (black) first: the rain map shows the old bitmap until the tiles are up
    stz ui_pal+12
    stz ui_pal+14
    lda #1
    sta ui_dirty
    jsr PacedWait               ; a WRAM DMA: at the top of a frame
    lda #.loword(BMP)
    sta WMADDL
    sep #$20
    .a8
    lda #^BMP & 1
    sta WMADDH
    stz DMAP1
    lda #<WMDATA
    sta BBAD1
    ldx RainTilesAddr
    stx A1T1L
    lda RainTilesAddr+2
    sta A1B1
    ldx #RAIN_TILES * 16
    stx DAS1L
    lda #$02
    sta MDMAEN
    rep #$20
    .a16
    ldx #0                      ; the map: the pattern's tiles repeated, palette 1, above the photo
    ldy #0
@row:
    tya                         ; eight rows a frame (the whole map is more than a frame's work)
    beq :+
    and #7
    bne :+
    phx
    phy
    jsr PacedWait
    ply
    plx
:   stz t1
@col:
    tya
    and #RAIN_ROWS - 1
    asl a
    asl a
    asl a
    asl a                       ; * RAIN_COLS
    sta t0
    lda t1
    and #RAIN_COLS - 1
    clc
    adc t0
    adc #4 | $2400
    sta f:MAPBUF,x
    inx
    inx
    inc t1
    lda t1
    cmp #32
    bne @col
    iny
    cpy #32
    bne @row
    lda text_dirty              ; the tiles with the map (PumpUploads sends the map ahead of the bitmap rows):
    ora #(1 << RAIN_TEXT_ROWS) - 1  ; under the text map they would stand still in the text colours
    sta text_dirty
    lda #1
    sta map_dirty
    sta rain_on
    stz rain_lvl
    stz rain_x                  ; from where the scroll rests (0, $3FF)
    lda #$03FF << 4
    sta rain_y
    rts
.assert RAIN_COLS = 16, error, "RainStart multiplies by 16"

; the text layer back: its map and colours (the caller clears the bitmap)
RainStop:
    lda rain_on
    beq @r
    stz rain_on
    stz rain_lvl
    jsr TextMapPaced
    lda #1
    sta map_dirty
    sta ui_dirty
    lda f:SysPalette+10
    sta ui_pal+10
    lda f:SysPalette+12
    sta ui_pal+12
    lda f:SysPalette+14
    sta ui_pal+14
@r: rts

; @fx play: a frame of the picture's animation every anim_rate frames (the colours go up in PumpUploads): a window
; of its entries, from anim_cg
AnimTick:
    lda anim_left
    beq @r
    dec anim_wait
    bpl @r
    lda anim_rate
    dec a
    sta anim_wait
    lda anim_ptr
    sta anim_src
    lda anim_ptr+2
    sta anim_src+2
    ldx anim_entry
    lda anim_ptr
    clc
    adc a:1,x                   ; bytes a frame
    sta anim_ptr
    lda a:3,x                   ; this frame's first entry: AnimStarts[frames - anim_left]
    and #$00FF
    sec
    sbc anim_left
    clc
    adc a:7,x
    tay
    lda a:0,y
    clc
    adc a:0,x                   ; + the CGRAM index
    and #$00FF
    sta anim_cg
    dec anim_left
    lda #1
    sta anim_dirty
@r: rts

ShakeX: .word 3, $FFFD, 2, $FFFE, 3, $FFFF, 1, $FFFE
ShakeY: .word $FFFE, 2, $FFFF, 1, 2, $FFFE, 1, 0

; ---------------------------------------------------------------- fades (master brightness)
; A = frames per step (the opening / demo skipped: at once)
FadeOut:
    sta t6
    lda blanked
    bne @done
@l:
    lda bright
    beq @off
    lda demo_quit
    bne @off
    dec bright
    lda t6
    jsr WaitFrames
    lda t6                      ; (WaitFrames keeps t6)
    bra @l
@off:
    lda #1
    sta blanked
    jsr WaitFrame
@done:
    rts

FadeIn:
    sta t6
    lda blanked
    beq :+
    stz bright
    stz blanked
:
@l:
    lda bright
    cmp #15
    bcs @done
    lda demo_quit
    bne @done
    inc bright
    lda t6
    jsr WaitFrames
    bra @l
@done:
    rts

; ---------------------------------------------------------------- pictures
; A = picture -> pic_cur, pic_entry, pal_src
SelectPic:
    sta pic_cur
    asl a
    asl a
    asl a
    asl a
    sta t0
    asl a
    asl a
    clc
    adc t0                      ; * 80
    sta pic_entry
    tax
    lda PicTable,x
    sta pal_src
    lda PicTable+2,x
    and #$00FF
    sta pal_src+2
    rts

; A = span (start | end << 8), X = row * 2 -> t2 = WRAM byte offset, t3 = byte length.
PhotoSpanDMA:
    sta t3
    and #$00FF
    sta t2
    lda t3
    xba
    and #$00FF
    sec
    sbc t2
    xba
    lsr a
    lsr a
    sta t3
    lda t2
    xba
    lsr a
    lsr a
    sta t2
    txa
    xba
    asl a
    asl a
    ora t2
    sta t2
    rts

; Restore photo_spans from ROM into WRAM, up to 8 KiB per frame, starting right after a WaitFrame.
RestoreRows:
    lda #8192
    sta rs_bytes                ; force a WaitFrame before the first slice
    stz rs_row
@row:
    ldx rs_row
    cpx #PHOTO_SPAN_BYTES
    jcs @done
    lda photo_spans,x
    jeq @next
    jsr PhotoSpanDMA
    lda rs_bytes
    clc
    adc t3
    cmp #8193
    bcc :+
    jsr WaitFrame
    stz rs_bytes
:   lda rs_bytes
    clc
    adc t3
    sta rs_bytes
    lda t2
    sta WMADDL
    sep #$20
    .a8
    lda #$01
    sta WMADDH
    lda #<WMDATA
    sta BBAD1
    rep #$20
    .a16
    lda rs_row
    lsr a
    adc rs_row                  ; row * 3, carry clear from shifting an even offset
    clc
    adc pic_entry
    tax
    lda PicTable+5,x            ; bank of the row
    and #$00FF
    beq @solid
    sep #$20
    .a8
    sta A1B1
    stz DMAP1
    rep #$20
    .a16
    lda t2
    and #$07FF                  ; offset within the source row
    clc
    adc PicTable+3,x
    sta A1T1L
    bra @go
@solid:
    sep #$20
    .a8
    lda #$08                    ; fixed source $FF: every bitplane set = colour 255
    sta DMAP1
    lda #^FFWord
    sta A1B1
    rep #$20
    .a16
    lda #.loword(FFWord)
    sta A1T1L
@go:
    lda t3
    sta DAS1L
    sep #$20
    .a8
    lda #$02
    sta MDMAEN
    rep #$20
    .a16
@next:
    inc rs_row
    inc rs_row
    jmp @row
@done:
    rts

; the WRAM photo to VRAM in forced blank: 16 KiB per frame
UploadPhotoNow:
    stz t5
@l:
    jsr WaitFrame
    sep #$20
    .a8
    lda #$80
    sta VMAIN
    lda #$01
    sta DMAP1
    lda #$18
    sta BBAD1
    lda #$7F
    sta A1B1
    rep #$20
    .a16
    lda t5
    lsr a
    sta VMADDL
    lda t5
    sta A1T1L
    lda #$4000
    sta DAS1L
    sep #$20
    .a8
    lda #$02
    sta MDMAEN
    rep #$20
    .a16
    lda t5
    clc
    adc #$4000
    sta t5
    cmp #$C000
    bne @l
    rts

; A = picture: WRAM <- ROM, silhouettes composited, then VRAM (forced blank: now; else by V-blank streaming)
LoadPic:
    stz anim_left               ; a new picture: no animation playing
    stz anim_dirty
    jsr SelectPic
    lda #PHOTO_COLS << 8         ; full-width spans
    ldx #PHOTO_SPAN_BYTES-2
:   sta photo_spans,x
    dex
    dex
    bpl :-
    jsr RestoreRows
    jsr CompositeAll
    jsr CalcRegion
    jsr TakeRegion
    lda #1
    sta pal_dirty
    jsr QueueTint
    lda blanked
    beq @stream
    jsr UploadPhotoNow
    jmp WaitUploads
@stream:
    jmp UploadPhotoSpans

UploadPhotoSpans:
    stz photo_next
    lda #1
    sta photo_dirty
    jmp WaitUploads

; ---------------------------------------------------------------- silhouettes
; slots: sil_key $FF free / 0 l / 1 c / 2 r / $80|x; sil_id; sil_x (tile); sil_col (0 blue, 1 white, 2 red)
ClearSlots:
    lda #$FFFF
    ldx #6
:   sta sil_key,x
    dex
    dex
    bpl :-
    rts

ClearSilSpans:
    ldx #PHOTO_SPAN_BYTES-2
:   stz sil_spans,x
    dex
    dex
    bpl :-
    rts

; Enclose spans A and t1 in a single span. Neither X nor Y changes.
MergeSpan:
    cmp #0
    beq @old
    sta t0
    lda t1
    beq @new
    cmp t0
    bcs :+
    lda t0
:   and #$FF00
    sta t2
    lda t1
    and #$00FF
    sta t1
    lda t0
    and #$00FF
    cmp t1
    bcc :+
    lda t1
:   ora t2
    rts
@new:
    lda t0
    rts
@old:
    lda t1
    rts

; new_c0 / new_c1 / new_top: the columns and top row covered by the silhouettes in the slots (a silhouette covers
; its rows top .. top + height - 1; the region runs from the top row down to the last photo row)
CalcRegion:
    lda #32
    sta new_c0
    stz new_c1
    lda #24
    sta new_top
    ldx #0
@l:
    lda sil_key,x
    cmp #$FFFF
    beq @n
    lda sil_id,x
    asl a
    asl a
    asl a
    tay
    lda SilTable+5,y            ; width
    and #$00FF
    clc
    adc sil_x,x
    cmp #33
    bcc :+
    lda #32
:   cmp new_c1
    bcc :+
    sta new_c1
:   lda sil_x,x
    cmp new_c0
    bcs :+
    sta new_c0
:   lda SilTable+1,y            ; top row
    and #$00FF
    cmp new_top
    bcs @n
    sta new_top
@n:
    inx
    inx
    cpx #8
    bne @l
    lda new_c1
    bne :+
    stz new_c0
:   rts

TakeRegion:
    lda new_c0
    sta reg_c0
    lda new_c1
    sta reg_c1
    lda new_top
    sta reg_top
    rts

; Show the slots: the union of the old and the new regions is restored from ROM, everything composited
; again in WRAM while VRAM keeps the old picture visible. Only differing tiles
; dissolve over eight ordered-pixel stages, with a minimum of four frames each.
ApplySils:
    stz sil_dirty
    jsr CalcRegion
    lda reg_c0
    sta rs_c0
    lda reg_c1
    sta rs_c1
    lda reg_top
    sta rs_top
    lda new_c1
    beq @merged                 ; no new silhouettes
    lda rs_c1
    bne :+
    lda new_c0                  ; no old ones
    sta rs_c0
    lda new_c1
    sta rs_c1
    lda new_top
    sta rs_top
    bra @merged
:   lda new_c0
    cmp rs_c0
    bcs :+
    sta rs_c0
:   lda new_c1
    cmp rs_c1
    bcc :+
    sta rs_c1
:   lda new_top
    cmp rs_top
    bcs @merged
    sta rs_top
@merged:
    lda rs_c1
    bne :+
    rts                         ; nothing before, nothing now
:   lda ui_state
    pha
    lda #ST_BUSY
    sta ui_state
    ; No pending DMA may read PHOTO while it is being restored/composited.
    ; No animated tile is queued until the entire target composition is ready.
    jsr WaitUploads
    lda tint_up
    sta sil_pal_old
    lda tint_up+2
    sta sil_pal_old+2
    ; Snapshot the settled WRAM tiles before restoring the packed photo spans.
    jsr SilBackup
    ldx #PHOTO_SPAN_BYTES-2
:   lda sil_spans,x
    sta photo_spans,x
    dex
    dex
    bpl :-
    jsr RestoreRows
    jsr CompositeAll
    jsr QueueTint
    lda tint_up
    sta sil_pal_new
    lda tint_up+2
    sta sil_pal_new+2
    stz tint_dirty              ; the tint changes gradually with the geometry
    lda new_c1
    bne @have_new
    ; With no incoming figure, keep the outgoing tint until it is gone.
    lda sil_pal_old
    sta sil_pal_new
    lda sil_pal_old+2
    sta sil_pal_new+2
@have_new:
    lda reg_c1
    bne @have_old
    ; An empty old picture uses no tint aliases: prepare the incoming colour
    ; now, rather than making a new blue figure pass through an old white tint.
    lda sil_pal_new
    sta sil_pal_old
    lda sil_pal_new+2
    sta sil_pal_old+2
    lda #1
    sta tint_dirty
@have_old:
    jsr TakeRegion
    jsr SilFindChanges
    lda sil_count
    bne @animate
    lda sil_pal_old
    cmp sil_pal_new
    bne @animate
    lda sil_pal_old+2
    cmp sil_pal_new+2
    beq @settled
@animate:
    lda #1
    sta sil_phase
@step:
    lda nmi_count
    sta sil_frame
    lda sil_count
    beq :+
    jsr SilBlend
:   jsr SilPalette
    lda sil_count
    beq @wait
    stz sil_upload
    lda #1
    sta sil_pending
@wait:
    jsr WaitUploads
@hold:
    lda nmi_count
    sec
    sbc sil_frame
    cmp #SIL_STEP_FRAMES
    bcs :+
    jsr WaitFrame
    bra @hold
:   inc sil_phase
    lda sil_phase
    cmp #SIL_STEPS+1
    bcc @step
@settled:
    stz sil_phase
    lda sil_pal_new
    sta tint_up
    lda sil_pal_new+2
    sta tint_up+2
    jsr QueueTint
    jsr WaitUploads
    pla
    sta ui_state
    rts

; A = PHOTO byte offset -> p1, the matching tile in the split old-picture buffer.
SilOldPointer:
    cmp #$7B00
    bcs @b
    clc
    adc #.loword(SIL_OLD_A)
    sta p1
    lda #$7E
    sta p1+2
    rts
@b:
    cmp #$BB00
    bcs @tail
    clc
    adc #.loword(SIL_OLD_B)-$7B00
    sta p1
    lda #$7F
    sta p1+2
    rts
@tail:
    sec
    sbc #$BB00
    clc
    adc #.loword(sil_tail)
    sta p1
    lda #$7E
    sta p1+2
    rts

; Iterate photo rows a tile at a time. PHOTO and the cached settled picture use identical tile offsets.
SilScanStart:
    lda rs_c0
    asl a
    asl a
    asl a
    asl a
    asl a
    asl a
    sta sil_scan
    lda rs_top
    xba
    asl a
    asl a
    asl a
    clc
    adc sil_scan
    sta sil_scan
    lda rs_c1
    asl a
    asl a
    asl a
    asl a
    asl a
    asl a
    sta sil_end
    stz sil_work
    rts
SilScanNext:
    lda sil_scan
    clc
    adc #64
    sta sil_scan
    and #$07FF
    sta t0
    lda sil_end
    and #$07FF
    cmp t0
    bne @done
    lda sil_scan
    clc
    adc #2048
    sec
    sbc sil_end
    sta sil_scan
    lda rs_c0
    asl a
    asl a
    asl a
    asl a
    asl a
    asl a
    clc
    adc sil_scan
    sta sil_scan
@done:
    lda sil_scan
    cmp #$C000
    rts

SilBackup:
    jsr PacedWait
    jsr SilScanStart
@tile:
    lda sil_work
    cmp #64
    bcc :+
    jsr PacedWait
    stz sil_work
:   inc sil_work
    lda sil_scan
    jsr SilOldPointer
    ldx sil_scan
    ldy p1
    phb
    lda p1+2
    cmp #$7F
    beq @bankf
    lda #63
    mvn #$7F, #$7E
    bra @copied
@bankf:
    lda #63
    mvn #$7F, #$7F
@copied:
    plb
    jsr SilScanNext
    bcc @tile
    rts

; Keep only tiles that actually change, with the changed pairs of bitplanes.
; Background and unchanged figures do not enter the animation DMA list.
SilFindChanges:
    jsr PacedWait
    stz sil_count
    jsr SilScanStart
@tile:
    lda sil_work
    cmp #24
    bcc :+
    jsr PacedWait
    stz sil_work
:   inc sil_work
    lda sil_scan
    jsr SilOldPointer
    ldx sil_scan
    ldy #0
    stz sil_planes
    lda #1
    sta sil_group
@group:
    stz t0
    lda #8
    sta t1
@word:
    lda [p1],y
    eor f:PHOTO,x
    ora t0
    sta t0
    inx
    inx
    iny
    iny
    dec t1
    bne @word
    lda t0
    beq :+
    lda sil_planes
    ora sil_group
    sta sil_planes
:   asl sil_group
    cpy #64
    bcc @group
    lda sil_planes
    beq @next
    ldx sil_count
    sta sil_tiles+2,x
    lda sil_scan
    sta sil_tiles,x
    txa
    clc
    adc #4
    sta sil_count
@next:
    jsr SilScanNext
    bcc @tile
    rts

; Progressively choose old/new pixels with a fixed ordered mask. Only differing
; plane pairs are touched, so the usual translucent blue figure needs one pair.
SilBlend:
    jsr PacedWait              ; each blend starts with a full main-thread budget
    stz sil_index
    stz sil_work
    lda sil_phase
    dec a
    asl a
    asl a
    asl a
    asl a
    asl a
    asl a
    clc
    adc #.loword(SilDissolveMasks)
    sta p2
    lda #^SilDissolveMasks
    sta p2+2
@tile:
    ldx sil_index
    lda sil_tiles+2,x
    sta sil_planes
    lda sil_tiles,x
    sta sil_scan
    jsr SilOldPointer
    ldy #0
@group:
    lsr sil_planes
    bcc @skip
    lda sil_work
    cmp #48
    bcc :+
    phy
    jsr PacedWait
    ply
    stz sil_work
:   inc sil_work
    tya
    clc
    adc sil_scan
    tax
    lda #8
    sta t0
@word:
    lda [p1],y
    eor f:PHOTO,x
    and [p2],y
    eor [p1],y
    sta [p1],y
    inx
    inx
    iny
    iny
    dec t0
    bne @word
    bra @next
@skip:
    tya
    clc
    adc #16
    tay
@next:
    cpy #64
    bcc @group
    lda sil_index
    clc
    adc #4
    sta sil_index
    cmp sil_count
    bcc @tile
    rts

; A palette bank may change from blue to white/red along with the masks.
; Interpolate only the 112 tint aliases; the base photo and BG2 text stay fixed.
SilPalette:
    lda tint_ok
    jeq @done
    lda sil_pal_old
    cmp sil_pal_new
    bne :+
    lda sil_pal_old+2
    cmp sil_pal_new+2
    jeq @done
:   jsr PacedWait              ; palette arithmetic gets its own frame budget
    lda sil_pal_old
    sta p0
    lda sil_pal_old+2
    sta p0+2
    lda sil_pal_new
    sta p1
    lda sil_pal_new+2
    sta p1+2
    ldy #0
@colour:
    lda [p0],y
    sta t0
    lda [p1],y
    sta t1
    stz t2
    lda #3
    sta t3
@component:
    lda t0
    and #31
    sta t4
    lda t1
    and #31
    sec
    sbc t4
    sta t5
    ldx sil_phase
    lda #0
@mul:
    clc
    adc t5
    dex
    bne @mul
    ; Signed division by eight (component differences can be negative).
    cmp #$8000
    ror a
    cmp #$8000
    ror a
    cmp #$8000
    ror a
    clc
    adc t4
    sta t4
    lda t3
    cmp #3
    beq @red
    cmp #2
    beq @green
    lda t4
    xba
    asl a
    asl a
    bra @merge
@green:
    lda t4
    asl a
    asl a
    asl a
    asl a
    asl a
    bra @merge
@red:
    lda t4
@merge:
    ora t2
    sta t2
    ldx #5
@shift:
    lsr t0
    lsr t1
    dex
    bne @shift
    dec t3
    bne @component
    lda t2
    sta sil_pal,y
    iny
    iny
    cpy #224
    bcs @queue
    tya
    and #63
    bne @colour
    phy
    jsr PacedWait              ; at most 32 RGB interpolations in a frame
    ply
    jmp @colour
@queue:
    lda #.loword(sil_pal)
    sta tint_up
    lda #$7E
    sta tint_up+2
    lda #1
    sta tint_dirty
@done:
    rts

; Four-by-four Bayer ranks grouped into eight levels; every word repeats the
; pixel mask in both bytes so all planes of a pixel change together.
SilDissolveMasks:
    .word $8888, $0000, $2222, $0000, $8888, $0000, $2222, $0000
    .word $8888, $0000, $2222, $0000, $8888, $0000, $2222, $0000
    .word $8888, $0000, $2222, $0000, $8888, $0000, $2222, $0000
    .word $8888, $0000, $2222, $0000, $8888, $0000, $2222, $0000
    .word $AAAA, $0000, $AAAA, $0000, $AAAA, $0000, $AAAA, $0000
    .word $AAAA, $0000, $AAAA, $0000, $AAAA, $0000, $AAAA, $0000
    .word $AAAA, $0000, $AAAA, $0000, $AAAA, $0000, $AAAA, $0000
    .word $AAAA, $0000, $AAAA, $0000, $AAAA, $0000, $AAAA, $0000
    .word $AAAA, $4444, $AAAA, $1111, $AAAA, $4444, $AAAA, $1111
    .word $AAAA, $4444, $AAAA, $1111, $AAAA, $4444, $AAAA, $1111
    .word $AAAA, $4444, $AAAA, $1111, $AAAA, $4444, $AAAA, $1111
    .word $AAAA, $4444, $AAAA, $1111, $AAAA, $4444, $AAAA, $1111
    .word $AAAA, $5555, $AAAA, $5555, $AAAA, $5555, $AAAA, $5555
    .word $AAAA, $5555, $AAAA, $5555, $AAAA, $5555, $AAAA, $5555
    .word $AAAA, $5555, $AAAA, $5555, $AAAA, $5555, $AAAA, $5555
    .word $AAAA, $5555, $AAAA, $5555, $AAAA, $5555, $AAAA, $5555
    .word $EEEE, $5555, $BBBB, $5555, $EEEE, $5555, $BBBB, $5555
    .word $EEEE, $5555, $BBBB, $5555, $EEEE, $5555, $BBBB, $5555
    .word $EEEE, $5555, $BBBB, $5555, $EEEE, $5555, $BBBB, $5555
    .word $EEEE, $5555, $BBBB, $5555, $EEEE, $5555, $BBBB, $5555
    .word $FFFF, $5555, $FFFF, $5555, $FFFF, $5555, $FFFF, $5555
    .word $FFFF, $5555, $FFFF, $5555, $FFFF, $5555, $FFFF, $5555
    .word $FFFF, $5555, $FFFF, $5555, $FFFF, $5555, $FFFF, $5555
    .word $FFFF, $5555, $FFFF, $5555, $FFFF, $5555, $FFFF, $5555
    .word $FFFF, $DDDD, $FFFF, $7777, $FFFF, $DDDD, $FFFF, $7777
    .word $FFFF, $DDDD, $FFFF, $7777, $FFFF, $DDDD, $FFFF, $7777
    .word $FFFF, $DDDD, $FFFF, $7777, $FFFF, $DDDD, $FFFF, $7777
    .word $FFFF, $DDDD, $FFFF, $7777, $FFFF, $DDDD, $FFFF, $7777
    .word $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF
    .word $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF
    .word $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF
    .word $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF, $FFFF

CompositeAll:
    jsr ClearSilSpans
    jsr PickTint
    ldx #0
@l:
    lda sil_key,x
    cmp #$FFFF
    beq :+
    phx
    jsr Composite
    plx
:   inx
    inx
    cpx #8
    bne @l
    rts

; tint_ok: the picture has translucent-figure colours (PicTable+75, the white / red block; the blue ones are
; colours 128-239 of its palette).  tint_col: the colour drawn translucent, white before red before blue (one
; scene shows a blue figure with a white one: the blue one is then drawn solid).
PickTint:
    stz tint_ok
    stz tint_col
    ldx pic_entry
    lda PicTable+77,x
    and #$00FF
    beq @d
    inc tint_ok
    ldx #0
@l:
    lda sil_key,x
    cmp #$FFFF
    beq @n
    lda sil_col,x
    cmp #1
    beq @white
    cmp #2
    bne @n
    lda tint_col
    bne @n                      ; white stays
    lda #2
    sta tint_col
    bra @n
@white:
    sta tint_col
@n:
    inx
    inx
    cpx #8
    bne @l
@d:
    rts

; the translucent-figure colours of tint_col to CGRAM 144-255 (after the photo colours)
QueueTint:
    lda tint_ok
    beq @d
    lda tint_col
    bne @alt
    lda pal_src
    clc
    adc #256                    ; colour 128 of the photo palette
    sta tint_up
    lda pal_src+2
    sta tint_up+2
    bra @q
@alt:
    ldx pic_entry
    cmp #2
    lda PicTable+75,x
    bcc :+
    adc #224-1                  ; red follows white (carry set)
:   sta tint_up
    lda PicTable+77,x
    and #$00FF
    sta tint_up+2
@q:
    lda #1
    sta tint_dirty
@d:
    rts

; X = slot * 2: composite that silhouette into the WRAM photo.
; Solid (no translucent-figure colours, or not tint_col), per pixel row of a tile, with cover c and rim r (mask
; bytes) and old plane words:
;   planes 0/1 = (old & ~c) | r | (red: c in plane 1)
;   planes 2/3 = (old & ~c) | c in plane 3 | (blue: c in plane 2)
;   planes 4-7 = old & ~c
; which gives colour 12/13 (blue body/rim), 10/11 (red), 8/9 (white).
; Translucent: no rim; the whole figure keeps the photo's colour with bit 7 set, the same colour seen through
; the figure (colours 144-255):  plane 7 = old | c
Composite:
    stz s_tr
    lda tint_ok
    beq :+
    lda sil_col,x
    cmp tint_col
    bne :+
    inc s_tr
:   lda sil_col,x
    ldy #0
    cmp #2
    bne :+
    ldy #$FF00
:   sty s_m0
    ldy #$FF00
    cmp #0
    bne :+
    ldy #$FFFF
:   sty s_m1
    lda sil_x,x
    sta c_x
    lda sil_id,x
    asl a
    asl a
    asl a
    tay
    lda SilTable,y
    and #$00FF
    sta c_ty
    lda SilTable+1,y
    and #$00FF
    asl a
    sta c_row
    lda SilTable+2,y
    sta p1                      ; row headers and tile stream
    ldx SilTable+6,y
    bne :+
    tax                         ; raw tiles use the stream as their base
:   stx p0                      ; raw tiles or indexed tile dictionary
    lda SilTable+4,y
    and #$00FF
    sta p0+2
    sta p1+2
    stz c_idx
    ldy #0                      ; mask offset
@trow:
    lda [p1],y                  ; first column | tile count << 8
    iny
    iny
    cmp #0
    jeq @row_done
    sta t0
    and #$00FF
    clc
    adc c_x
    sta c_start
    lda t0
    xba
    and #$00FF
    sta t3
    ldx p0
    cpx p1
    bne @indexed_row
    asl a
    asl a
    asl a
    asl a
    bra @row_size
@indexed_row:
    sty c_idx
@row_size:
    sta t0
    tya
    clc
    adc t0
    sta c_next
    lda c_start
    cmp #PHOTO_COLS
    jcs @next_row
    adc t3
    cmp #PHOTO_COLS+1
    bcc :+
    lda #PHOTO_COLS
:   sta t0
    sec
    sbc c_start
    sta c_left
    lda t0
    xba
    ora c_start
    sta t4
    ldx c_row
    jsr PhotoSpanDMA
    lda t2
    sta c_dest
    lda sil_spans,x
    sta t1
    lda t4
    jsr MergeSpan
    sta sil_spans,x
@tile:
    lda work_count
    cmp #TILES_PER_FRAME
    bcc :+
    phy
    jsr PacedWait
    ply
:   inc work_count
    ldx c_idx
    beq @raw_tile
    txy
    lda [p1],y                  ; index byte, followed by row data or the dictionary
    and #$00FF
    asl a
    asl a
    asl a
    asl a
    tay
    inc c_idx
@raw_tile:
    ldx c_dest
    lda #8
    sta c_n
    lda s_tr
    beq @px
    jmp @pxt
@px:
    lda [p0],y
    sta t1                      ; rim << 8 | cover
    and #$00FF
    beq @skip
    sta t2
    xba
    ora t2
    sta t3                      ; cover in both bytes
    eor #$FFFF
    sta t4                      ; keep mask
    lda t1
    xba
    and #$00FF
    sta t5                      ; rim in plane 0
    lda t3
    and s_m0
    ora t5
    sta t5
    lda f:PHOTO,x
    and t4
    ora t5
    sta f:PHOTO,x
    lda t3
    and s_m1
    sta t5
    lda f:PHOTO+16,x
    and t4
    ora t5
    sta f:PHOTO+16,x
    lda f:PHOTO+32,x
    and t4
    sta f:PHOTO+32,x
    lda f:PHOTO+48,x
    and t4
    sta f:PHOTO+48,x
@skip:
    inx
    inx
    iny
    iny
    dec c_n
    bne @px
    bra @tnext
@pxt:
    lda [p0],y
    and #$00FF                  ; cover (the rim is part of it)
    beq @skipt
    xba
    ora f:PHOTO+48,x
    sta f:PHOTO+48,x
@skipt:
    inx
    inx
    iny
    iny
    dec c_n
    bne @pxt
@tnext:
    dec c_left
    beq @next_row
    lda c_dest
    clc
    adc #64
    sta c_dest
    jmp @tile
@next_row:
    ldy c_next                  ; skip any tiles clipped off the right edge
@row_done:
    inc c_row
    inc c_row
    dec c_ty
    beq :+
    jmp @trow
:   rts

; VM side: the slot of key A (A = key byte) -> X = slot * 2, or a free one (carry set when new)
FindSlot:
    ldx #0
:   cmp sil_key,x
    beq @found
    inx
    inx
    cpx #8
    bne :-
    ldx #0
:   ldy sil_key,x
    cpy #$FFFF
    beq @free
    inx
    inx
    cpx #8
    bne :-
    ldx #6                      ; all taken: the last slot
@free:
    sec
    rts
@found:
    clc
    rts
