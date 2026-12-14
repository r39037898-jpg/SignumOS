[BITS 16]
[ORG 0x7E00]

stage2_start:
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov sp, 0x7C00

    mov si, msg_stage2
    call print_string_16

; ------------------------------------------------
; VBE SET MODE (640x480x8bpp)
; ------------------------------------------------
vbe_init:
    mov ax, 0x4F01
    mov cx, 0x0101
    mov di, 0x8000
    int 0x10
    cmp ax, 0x004F
    jne vbe_failed

    mov ax, 0x4F02
    mov bx, 0x0101
    or  bx, 0x4000          ; Linear Framebuffer (LFB) bitini set et
    int 0x10
    cmp ax, 0x004F
    jne vbe_failed

    ; Framebuffer bilgi alanini temizle
    xor ax, ax
    mov es, ax
    mov di, 0x9000
    mov cx, 16
    rep stosw

    ; Bilgileri Kernel icin kaydet (0x9000 bolgesine)
    mov eax, [0x8000 + 40]  ; PhysBasePtr
    mov [0x9000], eax
    mov ax, [0x8000 + 16]   ; Pitch
    mov [0x9004], ax
    mov al, [0x8000 + 25]   ; BPP
    mov [0x9006], al

    ; VBE modundan sonra BIOS print KULLANILAMAZ
    jmp enable_a20

vbe_failed:
    mov si, msg_vbe_fail
    call print_string_16
    jmp $

; ------------------------------------------------
; A20 Etkinlestirme
; ------------------------------------------------
enable_a20:
    in al, 0x92
    or al, 2
    out 0x92, al

; ------------------------------------------------
; 32-bit Protected Mode'a gecis
; ------------------------------------------------
    cli
    lgdt [gdt_descriptor]
    mov eax, cr0
    or eax, 1
    mov cr0, eax
    jmp CODE_SEG:protected_mode

; ------------------------------------------------
; PRINT 16-bit (Sadece Metin Modunda Calisir)
; ------------------------------------------------
print_string_16:
    mov ah, 0x0E
.loop:
    lodsb
    test al, al
    jz .done
    int 0x10
    jmp .loop
.done:
    ret

msg_stage2   db "Stage2 OK", 13, 10, 0
msg_vbe_fail db "VBE FAIL! OS Halted.", 13, 10, 0

; ------------------------------------------------
; GDT (flat 4GB, sadece 32-bit kod + veri)
; ------------------------------------------------
align 8
gdt_start:
gdt_null: dq 0
gdt_code:
    dw 0xFFFF, 0
    db 0, 10011010b, 11001111b, 0
gdt_data:
    dw 0xFFFF, 0
    db 0, 10010010b, 11001111b, 0
gdt_end:

gdt_descriptor:
    dw gdt_end - gdt_start - 1
    dd gdt_start

CODE_SEG equ gdt_code - gdt_start   ; 0x08
DATA_SEG equ gdt_data - gdt_start   ; 0x10

; ------------------------------------------------
; 32-bit Protected Mode
; Sayfalama YOK: flat 4GB, framebuffer (0xE0000000) dogrudan erisilebilir.
; ------------------------------------------------
[BITS 32]
protected_mode:
    mov ax, DATA_SEG
    mov ds, ax
    mov es, ax
    mov fs, ax
    mov gs, ax
    mov ss, ax
    mov esp, 0x90000

; ------------------------------------------------
; ATA PIO: sektor 7'den 1000 sektor -> 0x200000
; (ust sinir: 2041 sektor - sektor 2048'de FAT16 bolumu basliyor!)
; ebx = LBA, esi = kalan sektor, edi = hedef
; ------------------------------------------------
    cld
    mov edi, 0x200000
    mov ebx, 7
    mov esi, 1000

.sector_loop:
    mov edx, 0x1F6
    mov eax, ebx
    shr eax, 24
    and eax, 0x0F
    or  eax, 0xE0
    out dx, al

    mov edx, 0x1F2
    mov al, 1
    out dx, al

    mov edx, 0x1F3
    mov eax, ebx
    out dx, al

    mov edx, 0x1F4
    mov eax, ebx
    shr eax, 8
    out dx, al

    mov edx, 0x1F5
    mov eax, ebx
    shr eax, 16
    out dx, al

    mov edx, 0x1F7
    mov al, 0x20
    out dx, al

    ; ~400ns bekleme (gercek donanimda BSY gecikmeli set olabilir)
    in al, dx
    in al, dx
    in al, dx
    in al, dx

.wait_bsy:
    in  al, dx
    test al, 0x80
    jnz .wait_bsy

.wait_drq:
    in  al, dx
    test al, 0x08
    jz  .wait_drq

    mov edx, 0x1F0
    mov ecx, 256
    rep insw

    inc ebx
    dec esi
    jnz .sector_loop

    mov eax, 0x200000
    jmp eax

; Stage1 5 sektor (2560 bayt) okuyor ama VBE mode-info blogu 0x8000'e
; yaziliyor; stage2 ilk 512 bayti asarsa kendi kodunu ezer.
%if ($ - $$) > 512
%error "stage2 512 bayti asti: VBE bilgi blogu (0x8000) kodu ezer"
%endif
