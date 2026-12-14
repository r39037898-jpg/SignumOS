/*
 * SignumOS 32-bit cekirdek linker script'i.
 * stage2.asm cekirdegi 0x200000'e yukleyip dogrudan oraya atlar, bu yuzden
 * kernel_entry.o'nun .text'i EN BASTA olmali.
 */
OUTPUT_FORMAT(elf32-i386)
ENTRY(_start)

SECTIONS
{
    . = 0x200000;

    .text : {
        *kernel_entry.o(.text)
        *(.text .text.*)
    }

    .rodata : {
        *(.rodata .rodata.*)
    }

    .data : {
        *(.data .data.*)
    }

    .bss : {
        *(COMMON)
        *(.bss .bss.*)
    }

    /* objcopy -O binary NOBITS (.bss) bolumunu dosyaya yazmaz; arkasina
     * 1 bayt dolu bir bolum koyunca bss de sifir olarak dosyaya girer
     * (stage2 diskten oldugu gibi yukledigi icin bss'in sifir gelmesi sart). */
    .endmark : {
        BYTE(0)
    }

    /DISCARD/ : {
        *(.comment)
        *(.note*)
        *(.eh_frame*)
    }
}
