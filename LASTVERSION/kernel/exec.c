#include "exec.h"
#include "fat16.h"
#include "alloc.h"
#include "heap.h"
#include "task.h"
#include "string.h"
#include "types.h"
#include "tkx_api.h"

int exec_load(fat16_volume_t *vol, const char *filename, task_t **out_task) {
    if (!vol || !vol->mounted || !filename) return EXEC_ERR_NOT_FOUND;

    fat16_dirent_t dirent;
    if (!fat16_find_in_root(vol, filename, &dirent))
        return EXEC_ERR_NOT_FOUND;

    if (dirent.attr & FAT_ATTR_DIRECTORY)
        return EXEC_ERR_IS_DIR;

    if (dirent.size < sizeof(tkx_header_t))
        return EXEC_ERR_TOO_SMALL;



    uint8_t *filebuf = (uint8_t *)kmalloc(dirent.size);
    if (!filebuf) return EXEC_ERR_NOMEM;

    int n = fat16_read_file(vol, &dirent, filebuf, dirent.size);
    if (n < 0 || (uint32_t)n != dirent.size) {
        kfree(filebuf);
        return EXEC_ERR_IO;
    }

    tkx_header_t hdr;
    memcpy(&hdr, filebuf, sizeof(hdr));

    if (hdr.magic != TKX_MAGIC) {
        kfree(filebuf);
        return EXEC_ERR_BAD_MAGIC;
    }

    if (hdr.version != TKX_VERSION) {
        kfree(filebuf);
        return EXEC_ERR_BAD_VERSION;
    }

    if (hdr.image_size == 0 || hdr.entry_offset >= hdr.image_size) {
        kfree(filebuf);
        return EXEC_ERR_BAD_ENTRY;
    }


    uint64_t need = (uint64_t)sizeof(hdr) + hdr.image_size +
                    (uint64_t)hdr.reloc_count * 4;
    if (need > dirent.size) {
        kfree(filebuf);
        return EXEC_ERR_TRUNCATED;
    }



    uint64_t total_mem = (uint64_t)hdr.image_size + hdr.bss_size;

    uint64_t img_pages = (total_mem + PAGE_SIZE - 1) / PAGE_SIZE;
    void *image_base = alloc_pages(img_pages);
    if (!image_base) {
        kfree(filebuf);
        return EXEC_ERR_NOMEM;
    }

    memcpy(image_base, filebuf + sizeof(hdr), hdr.image_size);

    memset((uint8_t *)image_base + hdr.image_size, 0, hdr.bss_size);



    const uint8_t *reloc_tab = filebuf + sizeof(hdr) + hdr.image_size;
    uint32_t base32 = (uint32_t)(uintptr_t)image_base;

    for (uint32_t i = 0; i < hdr.reloc_count; i++) {
        uint32_t off;
        memcpy(&off, reloc_tab + (uint64_t)i * 4, 4);

        if (hdr.image_size < 4 || off > hdr.image_size - 4) {
            kfree(filebuf);
            free_pages(image_base, img_pages);
            return EXEC_ERR_BAD_RELOC;
        }

        uint32_t val;
        memcpy(&val, (uint8_t *)image_base + off, 4);
        val += base32;
        memcpy((uint8_t *)image_base + off, &val, 4);
    }

    kfree(filebuf);

    void (*entry_point)(void) =
        (void (*)(void))(uintptr_t)((uint8_t *)image_base + hdr.entry_offset);

    task_t *t = task_create(filename, entry_point, hdr.stack_size);
    if (!t) {
        free_pages(image_base, img_pages);
        return EXEC_ERR_TASK;
    }



    task_set_arg(t, (uint32_t)(uintptr_t)&g_tkos_api_table);

    t->image_base = image_base;
    t->image_pages = img_pages;

    if (out_task) *out_task = t;
    return EXEC_OK;
}

const char *exec_strerror(int result) {
    switch (result) {
        case EXEC_OK: return "Basarili";
        case EXEC_ERR_NOT_FOUND: return "Dosya bulunamadi";
        case EXEC_ERR_IS_DIR: return "Bu bir dizin, calistirilabilir dosya degil";
        case EXEC_ERR_TOO_SMALL: return "Dosya TKX basligindan kucuk";
        case EXEC_ERR_NOMEM: return "Bellek yetersiz";
        case EXEC_ERR_IO: return "Disk okuma hatasi";
        case EXEC_ERR_BAD_MAGIC: return "Gecersiz TKX imzasi (magic)";
        case EXEC_ERR_BAD_ENTRY: return "Gecersiz entry_offset veya image_size";
        case EXEC_ERR_TRUNCATED: return "Dosyada imaj/reloc verisi eksik (bozuk dosya)";
        case EXEC_ERR_TASK: return "Gorev (task) olusturulamadi";
        case EXEC_ERR_BAD_VERSION: return "Desteklenmeyen TKX surumu (32-bit icin v3 gerekli)";
        case EXEC_ERR_BAD_RELOC: return "Gecersiz relocation girdisi";
        default: return "Bilinmeyen hata";
    }
}
