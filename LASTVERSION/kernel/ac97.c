#include "ac97.h"
#include "pci.h"
#include "alloc.h"
#include "pit.h"
#include "task.h"
#include "string.h"
#include "types.h"

static inline void outb(uint16_t port, uint8_t val) {
    __asm__ volatile ("outb %0, %1" : : "a"(val), "Nd"(port));
}
static inline void outw(uint16_t port, uint16_t val) {
    __asm__ volatile ("outw %0, %1" : : "a"(val), "Nd"(port));
}
static inline void outl(uint16_t port, uint32_t val) {
    __asm__ volatile ("outl %0, %1" : : "a"(val), "Nd"(port));
}
static inline uint8_t inb(uint16_t port) {
    uint8_t ret;
    __asm__ volatile ("inb %1, %0" : "=a"(ret) : "Nd"(port));
    return ret;
}
static inline uint16_t inw(uint16_t port) {
    uint16_t ret;
    __asm__ volatile ("inw %1, %0" : "=a"(ret) : "Nd"(port));
    return ret;
}
static inline uint32_t inl(uint16_t port) {
    uint32_t ret;
    __asm__ volatile ("inl %1, %0" : "=a"(ret) : "Nd"(port));
    return ret;
}


#define NAM_RESET 0x00
#define NAM_MASTER_VOL 0x02
#define NAM_PCM_VOL 0x18


#define NABM_PO_BASE 0x10
#define PO_BDBAR (NABM_PO_BASE + 0x00)
#define PO_CIV (NABM_PO_BASE + 0x04)
#define PO_LVI (NABM_PO_BASE + 0x05)
#define PO_SR (NABM_PO_BASE + 0x06)
#define PO_CR (NABM_PO_BASE + 0x0B)
#define NABM_GLOB_CNT 0x2C
#define NABM_GLOB_STA 0x30

#define CR_RPBM 0x01
#define CR_RR 0x02
#define SR_DCH 0x01

#define GLOB_CNT_COLD_N 0x02
#define GLOB_STA_PCR 0x100


#define BDL_ENTRIES 32
#define BUF_BYTES 4096
#define BUF_SAMPLES (BUF_BYTES / 2)

typedef struct __attribute__((packed)) {
    uint32_t addr;
    uint16_t len;
    uint16_t flags;
} ac97_bd_t;

static uint16_t nam, nabm;
static ac97_bd_t *bdl;
static uint8_t *bufs;
static int is_ready = 0;

static int running = 0;
static uint32_t nxt = 0;
static uint32_t fill_off = 0;

static int wait_ticks(uint64_t ms, int (*done)(void)) {
    uint64_t end = pit_get_ticks() + ms;
    while (!done()) {
        if (pit_get_ticks() >= end) return 0;
    }
    return 1;
}

static int codec_ready(void) { return (inl(nabm + NABM_GLOB_STA) & GLOB_STA_PCR) != 0; }
static int po_reset_done(void) { return (inb(nabm + PO_CR) & CR_RR) == 0; }

static int po_reset(void) {
    outb(nabm + PO_CR, 0);
    outb(nabm + PO_CR, CR_RR);
    if (!wait_ticks(100, po_reset_done)) return -1;
    outl(nabm + PO_BDBAR, (uint32_t)(uintptr_t)bdl);
    running = 0;
    return 0;
}

const char *ac97_strerror(int err) {
    switch (err) {
        case AC97_OK: return "Basarili";
        case AC97_ERR_NO_DEVICE: return "PCI'da ses denetleyicisi bulunamadi";
        case AC97_ERR_BAR: return "BAR'lar I/O portu degil";
        case AC97_ERR_CODEC: return "AC97 kodegi hazir olmadi";
        case AC97_ERR_NOMEM: return "DMA bellegi alinamadi";
        case AC97_ERR_RESET: return "PCM cikis kutusu resetlenemedi";
        default: return "Bilinmeyen hata";
    }
}

int ac97_ready(void) { return is_ready; }

void ac97_set_volume(uint8_t level) {
    if (!is_ready) return;
    if (level > 31) level = 31;
    uint16_t att = (uint16_t)(31 - level);
    outw(nam + NAM_MASTER_VOL, (uint16_t)((att << 8) | att));
    outw(nam + NAM_PCM_VOL, (uint16_t)((att << 8) | att));
}

int ac97_init(void) {
    pci_loc_t loc;
    if (!pci_find_class(0x04, 0x01, &loc)) return AC97_ERR_NO_DEVICE;

    uint32_t bar0 = pci_read32(loc, 0x10);
    uint32_t bar1 = pci_read32(loc, 0x14);
    if (!(bar0 & 1) || !(bar1 & 1)) return AC97_ERR_BAR;
    nam = (uint16_t)(bar0 & 0xFFFC);
    nabm = (uint16_t)(bar1 & 0xFFFC);

    pci_enable(loc, PCI_CMD_IO | PCI_CMD_MASTER);

    outl(nabm + NABM_GLOB_CNT, GLOB_CNT_COLD_N);
    if (!wait_ticks(1000, codec_ready)) return AC97_ERR_CODEC;

    outw(nam + NAM_RESET, 0xFFFF);

    bdl = (ac97_bd_t *)alloc_pages(1);
    bufs = (uint8_t *)alloc_pages(BDL_ENTRIES * BUF_BYTES / PAGE_SIZE);
    if (!bdl || !bufs) return AC97_ERR_NOMEM;

    for (int i = 0; i < BDL_ENTRIES; i++) {
        bdl[i].addr = (uint32_t)(uintptr_t)(bufs + (uint32_t)i * BUF_BYTES);
        bdl[i].len = BUF_SAMPLES;
        bdl[i].flags = 0;
    }

    is_ready = 1;
    ac97_set_volume(24);

    if (po_reset() != 0) { is_ready = 0; return AC97_ERR_RESET; }
    nxt = 0;
    fill_off = 0;
    return AC97_OK;
}


static void wait_slot(void) {
    while (running) {
        if (inw(nabm + PO_SR) & SR_DCH) { running = 0; return; }
        if (nxt != inb(nabm + PO_CIV)) return;
        task_yield();
    }
}


static void commit(void) {
    if (running && (inw(nabm + PO_SR) & SR_DCH)) running = 0;

    if (!running) {

        po_reset();
        if (nxt != 0) {
            memcpy(bufs, bufs + (uint32_t)nxt * BUF_BYTES, BUF_BYTES);
            nxt = 0;
        }
        outb(nabm + PO_LVI, 0);
        outb(nabm + PO_CR, CR_RPBM);
        running = 1;
    } else {
        outb(nabm + PO_LVI, (uint8_t)nxt);
    }
    nxt = (nxt + 1) % BDL_ENTRIES;
    fill_off = 0;
}

void ac97_write(const int16_t *pcm, uint32_t frames) {
    if (!is_ready || !pcm) return;
    const uint8_t *src = (const uint8_t *)pcm;
    uint32_t bytes = frames * 4;

    while (bytes) {
        if (fill_off == 0) wait_slot();
        uint32_t room = BUF_BYTES - fill_off;
        uint32_t n = bytes < room ? bytes : room;
        memcpy(bufs + (uint32_t)nxt * BUF_BYTES + fill_off, src, n);
        fill_off += n;
        src += n;
        bytes -= n;
        if (fill_off == BUF_BYTES) commit();
    }
}

void ac97_stop(void) {
    if (!is_ready) return;
    outb(nabm + PO_CR, 0);
    po_reset();
    nxt = 0;
    fill_off = 0;
}

static int po_halted(void) { return (inw(nabm + PO_SR) & SR_DCH) != 0; }

void ac97_drain(void) {
    if (!is_ready) return;
    if (fill_off > 0) {
        memset(bufs + (uint32_t)nxt * BUF_BYTES + fill_off, 0, BUF_BYTES - fill_off);
        commit();
    }
    if (running) {
        wait_ticks(2000, po_halted);
        running = 0;
    }
}


static const int16_t sine48[48] = {
    0, 1044, 2071, 3061, 4000, 4870, 5657, 6347, 6928, 7391, 7727, 7932,
    8000, 7932, 7727, 7391, 6928, 6347, 5657, 4870, 4000, 3061, 2071, 1044,
    0, -1044, -2071, -3061, -4000, -4870, -5657, -6347, -6928, -7391, -7727, -7932,
    -8000, -7932, -7727, -7391, -6928, -6347, -5657, -4870, -4000, -3061, -2071, -1044
};

void ac97_test_tone(uint32_t ms) {
    int16_t blk[480 * 2];
    for (uint32_t i = 0; i < 480; i++) {
        blk[i * 2] = sine48[i % 48];
        blk[i * 2 + 1] = sine48[i % 48];
    }
    for (uint32_t t = 0; t < ms / 10; t++)
        ac97_write(blk, 480);
    ac97_drain();
}
