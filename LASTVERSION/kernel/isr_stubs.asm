[BITS 32]

;
; TKOS - ISR / IRQ Assembly Stub'lari (32-bit)
;
; Her interrupt icin iki katman:
;   1. Assembly stub : register'lari kaydeder, C dispatch'i cagirir
;   2. C idt_dispatch(): uygun handler'i cagirir, EOI gonderir
;
; NOT: Bazi exception'lar CPU tarafindan otomatik error code iter
; (8, 10-14, 17). Digerleri icin dummy 0 iteriz, stack yapisi hep ayni.
;

extern idt_dispatch

; Error code ITMEYEN exception icin stub
%macro ISR_NOERR 1
global isr%1
isr%1:
    cli
    push    dword 0         ; dummy error code
    push    dword %1        ; vektor numarasi
    jmp     isr_common
%endmacro

; Error code ITEN exception icin stub
%macro ISR_ERR 1
global isr%1
isr%1:
    cli
    push    dword %1        ; vektor numarasi (error code zaten stack'te)
    jmp     isr_common
%endmacro

; IRQ stub'i
%macro IRQ_STUB 1
global irq%1
irq%1:
    cli
    push    dword 0                 ; dummy error code
    push    dword (0x20 + %1)       ; vektor numarasi
    jmp     isr_common
%endmacro

; ------------------------------------------------
; Exception stub'lari
; ------------------------------------------------
ISR_NOERR 0
ISR_NOERR 1
ISR_NOERR 2
ISR_NOERR 3
ISR_NOERR 4
ISR_NOERR 5
ISR_NOERR 6
ISR_NOERR 7
ISR_ERR   8
ISR_NOERR 9
ISR_ERR   10
ISR_ERR   11
ISR_ERR   12
ISR_ERR   13
ISR_ERR   14
ISR_NOERR 15
ISR_NOERR 16
ISR_ERR   17
ISR_NOERR 18
ISR_NOERR 19

; ------------------------------------------------
; IRQ stub'lari (PIC offset 0x20)
; ------------------------------------------------
IRQ_STUB  0     ; Timer
IRQ_STUB  1     ; Keyboard
IRQ_STUB  2
IRQ_STUB  3
IRQ_STUB  4
IRQ_STUB  5
IRQ_STUB  6
IRQ_STUB  7
IRQ_STUB  8     ; RTC
IRQ_STUB  9
IRQ_STUB  10
IRQ_STUB  11
IRQ_STUB  12    ; Mouse
IRQ_STUB  13
IRQ_STUB  14    ; ATA1
IRQ_STUB  15    ; ATA2

; Bilinmeyen vektorler icin NOP handler
global irq_nop
irq_nop:
    cli
    push    dword 0
    push    dword 0xFF      ; bilinmeyen vektor
    jmp     isr_common

; ------------------------------------------------
; Ortak ISR giris noktasi
;
; Giriste stack (asagidan yukari):
;   [esp+0]   vektor numarasi
;   [esp+4]   error code
;   [esp+8]   EIP      <- int_frame_t baslangici
;   [esp+12]  CS
;   [esp+16]  EFLAGS
; (ring 0 -> ring 0: ESP/SS itilmez)
;
; pushad sonrasi (8 register = 32 bayt):
;   [esp+32] vektor, [esp+36] error code, [esp+40] EIP...
; ------------------------------------------------
isr_common:
    pushad                  ; eax ecx edx ebx esp ebp esi edi

    ; Data segment'leri kernel segment'e ayarla
    mov     ax, 0x10        ; DATA_SEG (stage2.asm ile uyumlu)
    mov     ds, ax
    mov     es, ax
    mov     fs, ax
    mov     gs, ax

    ; idt_dispatch(uint32_t vektor, int_frame_t *frame)  [cdecl]
    mov     eax, [esp + 32]         ; vektor numarasi
    lea     ebx, [esp + 40]         ; int_frame_t* (EIP'ten baslayan)
    push    ebx                     ; 2. arguman
    push    eax                     ; 1. arguman
    call    idt_dispatch
    add     esp, 8

    popad

    ; Vektor numarasi ve error code'u temizle
    add     esp, 8

    iretd
