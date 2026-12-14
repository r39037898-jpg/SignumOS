#pragma once
#include "types.h"



typedef struct {
    uint8_t bus, dev, fn;
} pci_loc_t;

#define PCI_CMD_IO 0x0001
#define PCI_CMD_MEM 0x0002
#define PCI_CMD_MASTER 0x0004

uint32_t pci_read32(pci_loc_t l, uint8_t off);
void pci_write32(pci_loc_t l, uint8_t off, uint32_t val);
uint16_t pci_read16(pci_loc_t l, uint8_t off);


int pci_find_device(uint16_t vendor, uint16_t device, pci_loc_t *out);
int pci_find_class(uint8_t cls, uint8_t subclass, pci_loc_t *out);


void pci_enable(pci_loc_t l, uint16_t flags);
