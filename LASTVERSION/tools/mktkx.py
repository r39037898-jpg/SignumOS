#!/usr/bin/env python3
"""
TKOS - TKX header uretici (v3, 32-bit, relocation'li).

tkx_header_t (exec.h, 28 byte, little-endian, packed):
    uint32_t magic;         "TKX1" = 0x31584B54
    uint32_t version;       3
    uint32_t entry_offset;
    uint32_t image_size;
    uint32_t stack_size;
    uint32_t bss_size;
    uint32_t reloc_count;

Dosya duzeni: [header][body (image_size bayt)][reloc_count x uint32 offset]

Kullanim:
    mktkx.py <body_file> <out.tkx> <entry_offset> <stack_size> <bss_size> <prog.elf>

body_file : .text+.rodata+.data'nin ham binary hali (objcopy -O binary)
prog.elf  : ld -q (--emit-relocs) ile baglanmis, 0 tabanli ELF32.
            Buradaki R_386_32 relocation'larin yerleri (r_offset) tabloya
            yazilir; exec_load bunlara yukleme adresini ekler.
            PC-relative (R_386_PC32/PLT32) olanlar duzeltme gerektirmez.
            GOT/GOTOFF/TLS gibi turler desteklenmez -> -fno-pic ile derleyin.
"""
import struct
import sys

SHT_NOBITS = 8
SHT_REL = 9
SHF_ALLOC = 0x2

R_386_32 = 1
R_386_PC32 = 2
R_386_PLT32 = 4
NO_FIXUP_TYPES = {R_386_PC32, R_386_PLT32}


def parse_int(s):
    return int(s, 0)


def collect_relocs(elf_path, image_size):
    with open(elf_path, "rb") as f:
        data = f.read()

    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        sys.exit(f"HATA: {elf_path} little-endian ELF32 degil")

    e_shoff, = struct.unpack_from("<I", data, 0x20)
    e_shentsize, e_shnum, _shstrndx = struct.unpack_from("<HHH", data, 0x2E)

    secs = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        (sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size,
         sh_link, sh_info, sh_align, sh_entsize) = struct.unpack_from("<10I", data, off)
        secs.append(dict(type=sh_type, flags=sh_flags, offset=sh_offset,
                         size=sh_size, info=sh_info))

    offsets = []
    for s in secs:
        if s["type"] != SHT_REL:
            continue
        target = secs[s["info"]]
        # Sadece imaja giren (ALLOC, dosyada yer kaplayan) bolumlerin relocation'lari
        if not (target["flags"] & SHF_ALLOC) or target["type"] == SHT_NOBITS:
            continue

        for k in range(s["size"] // 8):
            r_offset, r_info = struct.unpack_from("<II", data, s["offset"] + k * 8)
            rtype = r_info & 0xFF
            if rtype == R_386_32:
                if r_offset + 4 > image_size:
                    sys.exit(f"HATA: reloc offset 0x{r_offset:x} imaj disinda")
                offsets.append(r_offset)
            elif rtype in NO_FIXUP_TYPES:
                continue
            else:
                sys.exit(f"HATA: desteklenmeyen relocation turu {rtype} "
                         f"(0x{r_offset:x}); -fno-pic -fno-pie ile derleyin")

    return sorted(set(offsets))


def main():
    if len(sys.argv) != 7:
        print(__doc__)
        sys.exit(1)

    body_path, out_path, entry_s, stack_s, bss_s, elf_path = sys.argv[1:7]

    with open(body_path, "rb") as f:
        body = f.read()

    entry_offset = parse_int(entry_s)
    image_size = len(body)
    stack_size = parse_int(stack_s)
    bss_size = parse_int(bss_s)

    if entry_offset >= image_size:
        sys.exit(f"HATA: entry_offset (0x{entry_offset:x}) >= image_size (0x{image_size:x})")

    relocs = collect_relocs(elf_path, image_size)

    header = struct.pack("<7I", 0x31584B54, 3, entry_offset, image_size,
                         stack_size, bss_size, len(relocs))
    assert len(header) == 28, f"beklenmeyen header boyutu: {len(header)}"

    with open(out_path, "wb") as f:
        f.write(header)
        f.write(body)
        for r in relocs:
            f.write(struct.pack("<I", r))

    print(f"OK -> {out_path}")
    print(f"  entry_offset = 0x{entry_offset:x}")
    print(f"  image_size   = {image_size} byte")
    print(f"  stack_size   = {stack_size} byte")
    print(f"  bss_size     = {bss_size} byte")
    print(f"  reloc_count  = {len(relocs)}")


if __name__ == "__main__":
    main()
