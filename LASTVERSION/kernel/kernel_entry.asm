[BITS 32]

global _start
extern kernel_main

DATA_SEG equ 0x10               ; stage2.asm GDT'sindeki veri selector'u

_start:
    ; Segment registerlari DATA_SEG'e ayarla.
    ; DIKKAT: 64-bit'te 0 yuklemek serbestti, 32-bit PM'de ds=0 (null
    ; selector) ile bellege erisince #GP olur.
    mov ax, DATA_SEG
    mov ds, ax
    mov es, ax
    mov fs, ax
    mov gs, ax
    mov ss, ax

    ; Stack: 0x290000
    mov esp, 0x290000
    xor ebp, ebp

    ; Direction flag temizle
    cld

    ; SSE aktifleme KALDIRILDI: 32-bit cekirdek -mno-sse ile derlenecek.

    call kernel_main

.hang:
    hlt
    jmp .hang
