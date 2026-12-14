[BITS 32]

;
; TKOS - Context Switch (32-bit, cdecl)
;
; void sched_context_switch(task_t *prev, task_t *next);
;   [esp+4] = prev
;   [esp+8] = next
;
; Fonksiyon cagrisinin kendisi context switch'tir:
;   - Kaydederken: return adresi -> prev->eip, (esp+4) -> prev->esp
;     (yani prev ileride "ret" etmis gibi devam eder)
;   - Yuklerken: esp = next->esp, jmp next->eip
;
; Sadece cdecl'de callee-saved olan ebx/ebp/esi/edi + eflags kaydedilir;
; eax/ecx/edx zaten caller-saved.
;

global sched_context_switch

; task_t offset'leri (task.h'deki _Static_assert'lerle ayni olmali)
%define TASK_EIP        48
%define TASK_EFLAGS     52
%define TASK_ESP        56
%define TASK_EBX        60
%define TASK_EBP        64
%define TASK_ESI        68
%define TASK_EDI        72
%define TASK_FPU        76

sched_context_switch:
    mov     eax, [esp + 4]          ; eax = prev
    mov     edx, [esp + 8]          ; edx = next

    ; --- prev'in durumunu kaydet ---
    mov     ecx, [esp]              ; return adresi
    mov     [eax + TASK_EIP], ecx
    lea     ecx, [esp + 4]          ; ret sonrasi esp
    mov     [eax + TASK_ESP], ecx

    pushfd
    pop     ecx
    mov     [eax + TASK_EFLAGS], ecx    ; IF dahil, cli'den ONCE yakalandi
    cli                                 ; gecis boyunca kesme yok

    mov     [eax + TASK_EBX], ebx
    mov     [eax + TASK_EBP], ebp
    mov     [eax + TASK_ESI], esi
    mov     [eax + TASK_EDI], edi

    ; FPU/SSE (fpu_state su an hep NULL; 386 hedefinde hic calismaz)
    mov     ecx, [eax + TASK_FPU]
    test    ecx, ecx
    jz      .skip_fxsave
    fxsave  [ecx]
.skip_fxsave:

    ; --- next'i yukle ---
    mov     ecx, [edx + TASK_FPU]
    test    ecx, ecx
    jz      .skip_fxrstor
    fxrstor [ecx]
.skip_fxrstor:

    mov     ebx, [edx + TASK_EBX]
    mov     ebp, [edx + TASK_EBP]
    mov     esi, [edx + TASK_ESI]
    mov     edi, [edx + TASK_EDI]

    mov     esp, [edx + TASK_ESP]

    push    dword [edx + TASK_EFLAGS]
    popfd                               ; (IF burada geri gelebilir)

    jmp     dword [edx + TASK_EIP]
