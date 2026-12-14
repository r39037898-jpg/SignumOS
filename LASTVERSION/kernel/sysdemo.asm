[BITS 64]
default rel                 ; TUM adresleme RIP-relative - PIC zorunlulugu

; --- TKX Basligi (32 byte, exec.h/tkx_header_t ile birebir ayni) ---
    dd 0x31584B54            ; magic "TKX1"
    dd 1                     ; version
    dq entry - image_start   ; entry_offset
    dq image_end - image_start ; image_size
    dq 8192                  ; stack_size (8KB)

image_start:
entry:
    ; --- Karsilama mesaji (SYS_WRITE = 1) ---
    lea rdi, [msg_welcome]
    mov rax, 1
    int 0x80

    ; --- Kisa bip sesi (SYS_SND_FREQ = 21, 440 Hz ~ 300ms) ---
    mov rdi, 440
    mov rax, 21
    int 0x80

    mov rdi, 300
    mov rax, 3               ; SYS_SLEEP
    int 0x80

    xor rdi, rdi
    mov rax, 21              ; SYS_SND_FREQ(0) - durdur
    int 0x80

    ; --- Framebuffer'a kucuk cyan bir kare ciz (50,50)-(70,70) ---
    ; SYS_FB_FILLRECT = 19 : a1=x a2=y a3=w a4=h a5=renk
    mov rdi, 50               ; x
    mov rsi, 50               ; y
    mov rdx, 20               ; w
    mov rcx, 20               ; h
    mov r8,  11               ; renk = Cyan
    mov rax, 19
    int 0x80

    ; --- Kullanicidan bir tus bekle (SYS_GETC = 11, bloklar) ---
    lea rdi, [msg_prompt]
    mov rax, 1
    int 0x80

    mov rax, 11               ; SYS_GETC
    int 0x80
    ; RAX = okunan karakter (dusuk byte)

    mov rdi, rax               ; SYS_PUTC(karakter) ile geri yazdir
    mov rax, 2
    int 0x80

    ; --- Klavye odagini shell'e geri ver (SYS_KBD_UNFOCUS = 10) ---
    mov rax, 10
    int 0x80

    lea rdi, [msg_bye]
    mov rax, 1
    int 0x80

    ; --- Cik (SYS_EXIT = 0) ---
    xor rdi, rdi
    mov rax, 0
    int 0x80

.hang:                        ; guvenlik agi
    jmp .hang

msg_welcome: db "Genisletilmis syscall ABI demosu!", 10, 0
msg_prompt:  db "Bir tusa basin: ", 0
msg_bye:     db 10, "Tesekkurler, cikiliyor.", 10, 0

image_end:
