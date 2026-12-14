[BITS 16]
[ORG 0x600]

; ======================================================================
; SignumOS LIVE CD yukleyicisi  (El Torito, no-emulation, 2048 bayt)
;
; BIOS bu dosyanin ilk 2048 baytini 0x7C00'a yukler ve atlar (CS=0x07C0,
; IP=0, DL=CD surucu no). Burada:
;   1. kendimizi 0x0600'e tasiriz (sonradan 0x7C00'a MBR okuyabilmek icin)
;   2. siyah ekranda "ESC for MBR Boot / WAIT for LIVE Boot (10)" gosteririz
;   3. ESC -> birincil diskin MBR'ini (0x80) 0x7C00'a okuyup ona atlariz
;   4. 10 sn dolarsa LIVE: ISO'daki yuku (payload) INT 13h/42h ile 0x10000'a
;      okur, VBE 640x480x8 kurar, 32-bit korumali moda gecer, kernel'i
;      0x200000'a kopyalar ve oraya atlar.
;
; Derleme (build.sh, NASM): 0x0600'e baglanir, cikti tam 2048 bayt olmali
;   nasm -f bin boot/live.asm -o build/live.bin
;
; ISO'da dosya:  [ bu yukleyici: 2048 bayt ][ payload ... ]
; genisoimage/xorriso -boot-info-table ile 8..63. baytlara "boot info table"
; yazilir (bi_pvd, bi_file = dosyanin ISO LBA'si, bi_length = bayt).
;
; Payload (0x10000'da, 512 bayt basliklidir):
;    +0  magic 'SGSP' (0x50534753)   +4  surum (1)
;    +8  stage1_off  +12 stage1_size  +16 stage2_off +20 stage2_size
;    +24 kernel_off  +28 kernel_size  (ofsetler payload basina gore)
; Kernel'e birakilan bilgi (0x9100): [0]='LIVE' (0x4556494C) [4]=payload adresi
; ======================================================================

PAYLOAD_SEG      equ 0x1000        ; payload 0x10000'a okunur
PAYLOAD_ADDR     equ 0x10000
MAX_SECTORS      equ 280        ; 2048'lik sektor; 0x10000 + 573 KB < 0x9F000
KERNEL_ADDR      equ 0x200000
KERNEL_REGION    equ 512000        ; kernel + .bss icin sifirlanan bolge (build.sh siniri)
BOOTINFO_ADDR    equ 0x9100
BOOTINFO_MAGIC   equ 0x4556494C        ; "LIVE"
PAYLOAD_MAGIC    equ 0x50534753        ; "SGSP"
WAIT_TICKS       equ 182        ; ~10 sn (18.2 Hz)

start:
    jmp short real_start  ; EB xx (2 bayt)
times 64 - ($ - $$) db 0    ; 8..63: boot info table (ISO araci doldurur)

; ---------------------------------------------------------------------
; BIOS buradan gelir: adres 0x7C00 (burada 0x0600 icin baglandik, ama
; tasinana kadar sadece goreli atlama ve register kullanilir).
; ---------------------------------------------------------------------
real_start:
    cli
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov sp, 0x7C00
    cld
    mov si, 0x7C00  ; kaynak: BIOS'un yukledigi yer
    mov di, 0x0600  ; hedef : baglandigimiz yer
    mov cx, 1024  ; 2048 bayt = 1024 kelime
    rep movsw
    jmp 0x0000:main

; ---------------------------------------------------------------------
main:
    mov [boot_drive], dl  ; BIOS'un verdigi surucu (CD)
    sti

    mov ax, 0x0003  ; 80x25 metin modu: ekran silinir, siyah zemin
    int 0x10

    ; beklemeden once klavye tamponunu bosalt (eski tus basimlari sayilmasin)
.Lflush:
    mov ah, 1
    int 0x16
    jz .Lflushed
    xor ax, ax
    int 0x16
    jmp .Lflush
.Lflushed:

    mov si, msg_esc
    call print
    mov si, msg_wait
    call print

    mov ah, 3  ; imlecin yeri: sayac buraya yazilacak
    xor bh, bh
    int 0x10
    mov [cur_row], dh
    mov [cur_col], dl

    mov word [ticks_left], WAIT_TICKS
    mov word [last_secs], 0xFFFF
    xor ax, ax
    int 0x1A  ; CX:DX = saat tiki
    mov [last_tick], dx
    call show_secs

.Lwait:
    mov ah, 1  ; tus var mi?
    int 0x16
    jz .Lnokey
    xor ax, ax  ; oku
    int 0x16
    cmp al, 0x1B  ; ESC mi?
    je mbr_boot
    jmp .Lwait
.Lnokey:
    xor ax, ax
    int 0x1A
    cmp dx, [last_tick]
    je .Lwait  ; tik degismedi
    mov [last_tick], dx
    dec word [ticks_left]
    call show_secs
    cmp word [ticks_left], 0
    jne .Lwait
    jmp live_boot

; ---------------------------------------------------------------------
; ESC: birincil diske kurulum yapilmis gibi diskten ac (MBR zinciri)
; ---------------------------------------------------------------------
mbr_boot:
    mov dword [BOOTINFO_ADDR], 0  ; LIVE isareti kalmasin
    mov si, msg_mbr
    call print

    xor ax, ax
    mov es, ax
    mov ax, 0x0201  ; oku, 1 sektor
    mov cx, 0x0001  ; silindir 0, sektor 1
    mov dx, 0x0080  ; kafa 0, surucu 0x80
    mov bx, 0x7C00
    int 0x13
    jc .Lmbr_fail
    cmp word [0x7DFE], 0xAA55
    jne .Lmbr_fail
    mov dl, 0x80
    xor ax, ax
    mov es, ax
    jmp 0x0000:0x7C00

.Lmbr_fail:
    mov si, msg_mbr_fail
    call print
    ; LIVE acilisa devam

; ---------------------------------------------------------------------
; LIVE acilis
; ---------------------------------------------------------------------
live_boot:
    mov si, msg_load
    call print

    ; INT 13h genisletilmis okuma var mi?
    mov ah, 0x41
    mov bx, 0x55AA
    mov dl, [boot_drive]
    int 0x13
    jc near .Lno_ext
    cmp bx, 0xAA55
    jne near .Lno_ext

    ; payload: boot dosyasinin ikinci 2048'lik sektorunden itibaren
    mov eax, [start + 12]  ; bi_file (boot dosyasinin LBA'si)
    test eax, eax
    jz near .Lbad_table
    inc eax
    mov [dap_lba], eax
    mov eax, [start + 16]  ; bi_length (bayt)
    add eax, 2047
    shr eax, 11  ; toplam sektor
    dec eax  ; yukleyici sektoru haric
    jz near .Lbad_table
    cmp eax, MAX_SECTORS
    ja near .Lbig
    mov [sec_left], ax
    mov word [dap_seg], PAYLOAD_SEG
    mov word [dap_off], 0

.Lread:
    mov cx, [sec_left]
    test cx, cx
    jz .Lread_done
    cmp cx, 16  ; 16 sektor = 32 KB (64 KB sinirini asmaz)
    jbe .Lcnt
    mov cx, 16
.Lcnt:
    mov [dap_cnt], cx
    mov ah, 0x42
    mov dl, [boot_drive]
    mov si, dap
    int 0x13
    jc near .Lread_fail
    movzx ecx, word [dap_cnt]
    sub [sec_left], cx
    add [dap_lba], ecx
    shl cx, 7  ; sektor basina 0x80 paragraf
    add [dap_seg], cx
    jmp .Lread
.Lread_done:

    ; payload basligini dogrula
    mov ax, PAYLOAD_SEG
    mov es, ax
    cmp dword [es:0], PAYLOAD_MAGIC
    jne near .Lbad_payload
    mov eax, [es:24]  ; kernel_off
    mov [kern_off], eax
    mov eax, [es:28]  ; kernel_size
    mov [kern_size], eax
    xor ax, ax
    mov es, ax

    ; ------------------------------------------------------------------
    ; VBE 640x480x8 (LFB)  -- stage2.asm ile ayni
    ; ------------------------------------------------------------------
    mov ax, 0x4F01
    mov cx, 0x0101
    mov di, 0x8000
    int 0x10
    cmp ax, 0x004F
    jne .Lvbe_fail

    mov ax, 0x4F02
    mov bx, 0x4101  ; mod 0x101 + dogrusal framebuffer
    int 0x10
    cmp ax, 0x004F
    jne .Lvbe_fail

    xor ax, ax
    mov es, ax
    mov di, 0x9000
    mov cx, 16
    rep stosw  ; fb bilgi alani temizle

    mov eax, [0x8000 + 40]  ; PhysBasePtr
    mov [0x9000], eax
    mov ax, [0x8000 + 16]  ; Pitch
    mov [0x9004], ax
    mov al, [0x8000 + 25]  ; BPP
    mov [0x9006], al

    ; A20
    in al, 0x92
    or al, 2
    out 0x92, al

    ; 32-bit korumali moda gecis
    cli
    lgdt [gdt_desc]
    mov eax, cr0
    or al, 1
    mov cr0, eax
    jmp dword 0x0008:pm_entry

; --- hatalar -----------------------------------------------------------
.Lno_ext:
    mov si, err_noext
    jmp fatal
.Lbad_table:
    mov si, err_table
    jmp fatal
.Lbig:
    mov si, err_big
    jmp fatal
.Lread_fail:
    mov si, err_read
    jmp fatal
.Lbad_payload:
    mov si, err_payload
    jmp fatal
.Lvbe_fail:
    mov si, err_vbe
fatal:
    call print
.Lhang:
    cli
    hlt
    jmp .Lhang

; ---------------------------------------------------------------------
; yardimcilar
; ---------------------------------------------------------------------
print:  ; SI = 0 ile biten metin
    lodsb
    test al, al
    jz .Lp_done
    call putc
    jmp print
.Lp_done:
    ret

putc:  ; AL = karakter
    mov ah, 0x0E
    mov bx, 0x0007
    int 0x10
    ret

show_secs:  ; kalan saniyeyi sayac yerine yaz
    pusha
    mov ax, [ticks_left]
    mov bx, 10
    mul bx  ; DX:AX = tik * 10
    add ax, 181
    adc dx, 0
    mov bx, 182
    div bx  ; AX = yukari yuvarlanmis saniye (0..10)
    cmp ax, [last_secs]
    je .Lss_done
    mov [last_secs], ax
    push ax
    mov ah, 2  ; imleci sayac yerine al
    xor bh, bh
    mov dh, [cur_row]
    mov dl, [cur_col]
    int 0x10
    pop ax
    cmp ax, 10
    jb .Lss_one
    mov al, 0x31  ; "10"
    call putc
    mov al, 0x30
    call putc
    jmp .Lss_close
.Lss_one:
    push ax
    mov al, 0x20  ; " d"
    call putc
    pop ax
    add al, 0x30
    call putc
.Lss_close:
    mov al, 0x29  ; ")"
    call putc
.Lss_done:
    popa
    ret

; ---------------------------------------------------------------------
; 32-bit korumali mod: kernel'i 0x200000'a kopyala ve atla
; ---------------------------------------------------------------------
[BITS 32]
pm_entry:
    mov ax, 0x10
    mov ds, ax
    mov es, ax
    mov fs, ax
    mov gs, ax
    mov ss, ax
    mov esp, 0x90000
    cld

    mov esi, PAYLOAD_ADDR
    add esi, [kern_off]
    mov edi, KERNEL_ADDR
    mov ecx, [kern_size]
    add ecx, 3
    shr ecx, 2
    rep movsd

    ; kernel.bin'in sonundan 512000 baytlik bolgenin sonuna kadar sifirla:
    ; .bss dosyada yoktur ve sifir olmak zorundadir (eski diskli acilista
    ; stage2 1000 sektor okuyup bu alani disk sifirlariyla dolduruyordu).
    mov ecx, KERNEL_ADDR + KERNEL_REGION
    sub ecx, edi
    jbe .Lzero_done
    shr ecx, 2
    xor eax, eax
    rep stosd
.Lzero_done:

    mov dword [BOOTINFO_ADDR], BOOTINFO_MAGIC
    mov dword [BOOTINFO_ADDR + 4], PAYLOAD_ADDR

    mov eax, KERNEL_ADDR
    jmp eax

[BITS 16]
; ---------------------------------------------------------------------
; veri
; ---------------------------------------------------------------------
align 8
gdt:
    dq 0  ; null
    dq 0x00CF9A000000FFFF  ; 0x08: 32-bit kod, taban 0, limit 4 GB
    dq 0x00CF92000000FFFF  ; 0x10: 32-bit veri
gdt_end:
gdt_desc:
    dw gdt_end - gdt - 1
    dd gdt

boot_drive: db 0
cur_row:    db 0
cur_col:    db 0
align 2
last_tick:  dw 0
ticks_left: dw 0
last_secs:  dw 0
sec_left:   dw 0
align 4
kern_off:   dd 0
kern_size:  dd 0

dap:  ; INT 13h/42h disk adres paketi
    db 0x10, 0
dap_cnt:    dw 0
dap_off:    dw 0
dap_seg:    dw 0
dap_lba:    dd 0, 0

msg_esc:      db "ESC for MBR Boot", 13, 10, 0
msg_wait:     db "WAIT for LIVE Boot (", 0
msg_mbr:      db 13, 10, 13, 10, "Booting from primary disk (MBR)...", 13, 10, 0
msg_mbr_fail: db "MBR boot failed (no bootable primary disk). Starting LIVE...", 13, 10, 0
msg_load:     db 13, 10, "Loading SignumOS LIVE...", 13, 10, 0
err_noext:    db 13, 10, "ERROR: BIOS has no INT 13h extensions.", 13, 10, 0
err_table:    db 13, 10, "ERROR: boot info table missing (use -boot-info-table).", 13, 10, 0
err_big:      db 13, 10, "ERROR: LIVE payload too large.", 13, 10, 0
err_read:     db 13, 10, "ERROR: CD read failed.", 13, 10, 0
err_payload:  db 13, 10, "ERROR: LIVE payload header is bad.", 13, 10, 0
err_vbe:      db 13, 10, "ERROR: VBE 640x480x8 mode failed.", 13, 10, 0

times 2048 - ($ - $$) db 0    ; tam 2048 bayt (tasarsa derleme hata verir)
