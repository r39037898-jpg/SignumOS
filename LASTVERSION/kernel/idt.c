#include "idt.h"
#include "pic.h"
#include "fb_console.h"
#include "types.h"

static idt_gate_t idt[IDT_ENTRIES];
static idt_ptr_t idt_ptr;

static int_handler_t c_handlers[IDT_ENTRIES];



#define CODE_SEG 0x08

static inline void lidt(idt_ptr_t *ptr) {
    __asm__ volatile ("lidt (%0)" : : "r"(ptr));
}

static inline void sti(void) {
    __asm__ volatile ("sti");
}

static inline void cli(void) {
    __asm__ volatile ("cli");
}

void idt_set_gate(uint8_t num, uint32_t handler,
                  uint16_t selector, uint8_t type, uint8_t dpl) {
    idt[num].offset_low = (uint16_t)(handler & 0xFFFF);
    idt[num].selector = selector;
    idt[num].zero = 0;
    idt[num].type_attr = (uint8_t)(0x80 | ((dpl & 0x3) << 5) | (type & 0xF));
    idt[num].offset_high = (uint16_t)((handler >> 16) & 0xFFFF);
}

void idt_set_handler(uint8_t num, int_handler_t handler) {
    c_handlers[num] = handler;
}

static void default_irq_handler(int_frame_t *frame) {
    (void)frame;

    pic_send_eoi(7);
}

static const char *exception_names[] = {
    "Division by Zero",
    "Single Step",
    "NMI",
    "Breakpoint",
    "Overflow",
    "Bound Range Exceeded",
    "Invalid Opcode",
    "Device Not Available",
    "Double Fault",
    "Reserved",
    "Invalid TSS",
    "Segment Not Present",
    "Stack Fault",
    "General Protection Fault",
    "Page Fault",
    "Reserved",
    "x87 FP Exception",
    "Alignment Check",
    "Machine Check",
    "SIMD FP Exception",
};
#define EXCEPTION_NAMES_COUNT 20

static void exception_handler(int_frame_t *frame, uint8_t num) {
    cli();
    con_set_color(12, 0);
    con_print("\n\n*** TKOS KERNEL PANIC ***\n");
    con_print("Exception: ");
    if (num < EXCEPTION_NAMES_COUNT)
        con_print(exception_names[num]);
    else
        con_print("Unknown");
    con_print(" (");
    con_print_hex(num);
    con_print(")\n");
    con_print("EIP: ");
    con_print_hex(frame->eip);
    con_print("\nEFLAGS: ");
    con_print_hex(frame->eflags);


    con_print("\nErr: ");
    con_print_hex(((uint32_t *)frame)[-1]);
    con_print("\n\nSystem Halted.\n");
    for (;;) __asm__ volatile ("hlt");
}

void idt_dispatch(uint32_t num, int_frame_t *frame) {
    if (num < 0x20) {

        if (c_handlers[num]) {
            c_handlers[num](frame);
        } else {
            exception_handler(frame, (uint8_t)num);
        }
    } else {

        if (c_handlers[num]) {
            c_handlers[num](frame);
        } else {
            default_irq_handler(frame);
        }

        if (num >= 0x20 && num <= 0x2F) {
            pic_send_eoi((uint8_t)(num - 0x20));
        }
    }
}

void idt_init(void) {
    uint32_t i;


    for (i = 0; i < IDT_ENTRIES; i++)
        c_handlers[i] = 0;

    for (i = 0; i < IDT_ENTRIES; i++) {
        idt_set_gate((uint8_t)i,
                     (uint32_t)(uintptr_t)irq_nop,
                     CODE_SEG,
                     IDTET_IRQ,
                     0);
    }

    idt_set_gate(0x00, (uint32_t)(uintptr_t)isr0, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x01, (uint32_t)(uintptr_t)isr1, CODE_SEG, IDTET_TRAP, 0);
    idt_set_gate(0x02, (uint32_t)(uintptr_t)isr2, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x03, (uint32_t)(uintptr_t)isr3, CODE_SEG, IDTET_TRAP, 3);
    idt_set_gate(0x04, (uint32_t)(uintptr_t)isr4, CODE_SEG, IDTET_TRAP, 0);
    idt_set_gate(0x05, (uint32_t)(uintptr_t)isr5, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x06, (uint32_t)(uintptr_t)isr6, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x07, (uint32_t)(uintptr_t)isr7, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x08, (uint32_t)(uintptr_t)isr8, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x0D, (uint32_t)(uintptr_t)isr13, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x0E, (uint32_t)(uintptr_t)isr14, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(0x10, (uint32_t)(uintptr_t)isr16, CODE_SEG, IDTET_IRQ, 0);

    idt_set_gate(I_TIMER, (uint32_t)(uintptr_t)irq0, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(I_KEYBOARD, (uint32_t)(uintptr_t)irq1, CODE_SEG, IDTET_IRQ, 0);
    idt_set_gate(I_MOUSE, (uint32_t)(uintptr_t)irq12, CODE_SEG, IDTET_IRQ, 0);

    idt_ptr.limit = (uint16_t)(sizeof(idt_gate_t) * IDT_ENTRIES - 1);
    idt_ptr.base = (uint32_t)(uintptr_t)idt;
    lidt(&idt_ptr);
}
