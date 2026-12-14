#include "pci.h"
#include "types.h"

static inline void outl(uint16_t port, uint32_t val) {
    __asm__ volatile ("outl %0, %1" : : "a"(val), "Nd"(port));
}

static inline uint32_t inl(uint16_t port) {
    uint32_t ret;
    __asm__ volatile ("inl %1, %0" : "=a"(ret) : "Nd"(port));
    return ret;
}

#define PCI_ADDR 0xCF8
#define PCI_DATA 0xCFC

static uint32_t cfg_addr(pci_loc_t l, uint8_t off) {
    return 0x80000000u
         | ((uint32_t)l.bus << 16)
         | ((uint32_t)l.dev << 11)
         | ((uint32_t)l.fn << 8)
         | (uint32_t)(off & 0xFC);
}

uint32_t pci_read32(pci_loc_t l, uint8_t off) {
    outl(PCI_ADDR, cfg_addr(l, off));
    return inl(PCI_DATA);
}

void pci_write32(pci_loc_t l, uint8_t off, uint32_t val) {
    outl(PCI_ADDR, cfg_addr(l, off));
    outl(PCI_DATA, val);
}

uint16_t pci_read16(pci_loc_t l, uint8_t off) {
    uint32_t v = pci_read32(l, off);
    return (uint16_t)(v >> ((off & 2) * 8));
}


typedef int (*pci_match_t)(pci_loc_t l, uint32_t id, void *ctx);

static int pci_scan(pci_match_t match, void *ctx, pci_loc_t *out) {
    for (int bus = 0; bus < 256; bus++) {
        for (int dev = 0; dev < 32; dev++) {
            pci_loc_t l = { (uint8_t)bus, (uint8_t)dev, 0 };
            uint32_t id = pci_read32(l, 0x00);
            if ((id & 0xFFFF) == 0xFFFF) continue;

            uint8_t hdr = (uint8_t)(pci_read32(l, 0x0C) >> 16);
            int nfn = (hdr & 0x80) ? 8 : 1;

            for (int fn = 0; fn < nfn; fn++) {
                l.fn = (uint8_t)fn;
                id = pci_read32(l, 0x00);
                if ((id & 0xFFFF) == 0xFFFF) continue;
                if (match(l, id, ctx)) {
                    if (out) *out = l;
                    return 1;
                }
            }
        }
    }
    return 0;
}

static int match_vd(pci_loc_t l, uint32_t id, void *ctx) {
    (void)l;
    uint32_t *want = (uint32_t *)ctx;
    return id == *want;
}

static int match_class(pci_loc_t l, uint32_t id, void *ctx) {
    (void)id;
    uint32_t cc = pci_read32(l, 0x08) >> 16;
    return cc == *(uint32_t *)ctx;
}

int pci_find_device(uint16_t vendor, uint16_t device, pci_loc_t *out) {
    uint32_t want = ((uint32_t)device << 16) | vendor;
    return pci_scan(match_vd, &want, out);
}

int pci_find_class(uint8_t cls, uint8_t subclass, pci_loc_t *out) {
    uint32_t want = ((uint32_t)cls << 8) | subclass;
    return pci_scan(match_class, &want, out);
}

void pci_enable(pci_loc_t l, uint16_t flags) {
    uint32_t cmd = pci_read32(l, 0x04);
    cmd |= flags;
    cmd &= 0x0000FFFFu;
    pci_write32(l, 0x04, cmd);
}
