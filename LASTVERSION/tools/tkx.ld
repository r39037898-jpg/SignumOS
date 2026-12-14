/*
 * TKOS - TKX C Programlari icin Linker Script
 *
 * TKX yukleyicisi (exec.c) imaji BASE=0 varsayimi olmadan, RUNTIME'da
 * belirlenen bir adrese (alloc_pages first-fit) yukler. Bu yuzden:
 *   - Baglama adresi olarak 0x0 kullaniyoruz (kozmetik - kod zaten
 *     -fpic ile RIP-relative uretildigi icin gercek yuklenme adresi
 *     onemli degil).
 *   - .text/.rodata/.data BASTA, ardindan bss (dosyada yer kaplamaz).
 *   - _tkx_image_end ve _tkx_bss_end sembolleri, build_tkx.py'nin
 *     image_size/bss_size degerlerini header'a yazmasi icin okunur
 *     (bkz. tools/build_tkx.sh).
 */

ENTRY(tkx_main)

SECTIONS
{
    . = 0x0;

    .text : {
        *(.text.entry)   /* varsa tkx_main'i basa almak icin (opsiyonel) */
        *(.text*)
    }

    .rodata : {
        *(.rodata*)
    }

    .data : {
        *(.data*)
    }

    /* Buraya kadar olan her sey DOSYAYA YAZILIR (image_size icerigi) */
    _tkx_image_end = .;

    /* .bss dosyada yer kaplamaz - exec_load() zaten sifirlanmis bellek
     * ayirdigi icin (alloc_pages = CAlloc) burasi otomatik 0 olur. */
    .bss (NOLOAD) : {
        *(.bss*)
        *(COMMON)
    }
    _tkx_bss_end = .;

    /DISCARD/ : {
        *(.comment)
        *(.note*)
        *(.eh_frame*)
        *(.eh_frame_hdr*)
    }
}
