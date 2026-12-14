#!/usr/bin/env bash
set -euo pipefail

# =======================================================================
# SignumOS LIVE CD (ISO) derleme betigi
#
#   build/SignumOS.iso  : El Torito (no-emulation) acilabilir LIVE CD
#     LIVE.BIN = [ boot/live.asm yukleyicisi (2048 bayt) ][ payload ]
#     payload  = [ baslik 512 ][ stage1.bin ][ stage2.bin ][ kernel.bin ]
#   Kernel LIVE'da bellekten acilir; 'setup' komutu stage1/stage2/kernel'i
#   birincil diske yazar ve FAT16 bicimlendirir (eski dd + mkfs.fat adimlari).
#
# Gerekli araclar: nasm, clang, ld/objcopy, python3 ve
#                  genisoimage  (ya da xorriso)
# =======================================================================

ISO="build/SignumOS.iso"
ISODIR="build/iso"

mkdir -p build "$ISODIR"

# div64 EKLENDI: 32-bit'te uint64_t / ve % icin __udivdi3 vb. saglar
SRC_FILES="framebuffer fb_console marquee keyboard button mouse exec tkx_api \
string pcspk heap pic idt pit alloc sched ata fat16 div64 pci ac97 irig wav kernel_main"

ASM_FILES="kernel_entry isr_stubs sched_asm"

# ISO araci: genisoimage ya da xorriso (-as mkisofs)
if command -v genisoimage >/dev/null 2>&1; then
    MKISO=(genisoimage)
elif command -v xorriso >/dev/null 2>&1; then
    MKISO=(xorriso -as mkisofs)
elif command -v mkisofs >/dev/null 2>&1; then
    MKISO=(mkisofs)
else
    echo "HATA: genisoimage / xorriso yok. Kur:  sudo apt-get install genisoimage"
    exit 1
fi

echo "== [1/8] Boot dosyalari hazirlaniyor =="
# stage1.bin / stage2.bin: 'setup' ile diske yazilacak (ISO'nun icine gomulur)
[ -f boot/stage1.bin ] || { echo "HATA: boot/stage1.bin yok"; exit 1; }
nasm -f bin boot/stage2.asm -o boot/stage2.bin

# LIVE CD yukleyicisi (NASM): dosyadaki [ORG 0x600] ile 0x0600'e baglanir
nasm -f bin boot/live.asm -o build/live.bin
LSIZE=$(stat -c %s build/live.bin)
[ "$LSIZE" -eq 2048 ] || { echo "HATA: live.bin 2048 bayt olmali ($LSIZE)"; exit 1; }

echo "== [2/8] Assembly (nasm) dosyalari derleniyor =="
for f in $ASM_FILES; do
    nasm -f elf32 kernel/$f.asm -o build/$f.o
done

echo "== [3/8] C dosyalari derleniyor =="
for f in $SRC_FILES; do
    clang -target i386-unknown-none -march=i386 \
          -ffreestanding -fno-stack-protector \
          -fno-builtin -fno-pic -fno-pie \
          -mno-sse -mno-mmx \
          -Ikernel -O2 -c \
          kernel/$f.c -o build/$f.o
done

echo "== [4/8] Linker calisiyor =="
# kernel_entry.o ilk sirada (yukleyici dogrudan 0x200000'a atliyor)
ld -m elf_i386 -T linker.ld -nostdlib \
   build/kernel_entry.o \
   build/isr_stubs.o    \
   build/sched_asm.o    \
   build/framebuffer.o  \
   build/fb_console.o   \
   build/keyboard.o     \
   build/button.o       \
   build/string.o       \
   build/div64.o        \
   build/pic.o          \
   build/marquee.o      \
   build/fat16.o        \
   build/ata.o          \
   build/exec.o         \
   build/tkx_api.o      \
   build/mouse.o        \
   build/idt.o          \
   build/pit.o          \
   build/pcspk.o        \
   build/heap.o         \
   build/alloc.o        \
   build/sched.o        \
   build/pci.o          \
   build/ac97.o         \
   build/irig.o         \
   build/wav.o          \
   build/kernel_main.o  \
   -o build/kernel.elf

echo "== [5/8] kernel.bin cikartiliyor =="
objcopy -O binary build/kernel.elf build/kernel.bin

# 'setup' kernel'i LBA 7'ye yazar, FAT16 LBA 2048'de basliyor; LIVE yukleyicisi
# de payload'i 0x10000..0x9F000 arasina okur: kernel 512000 baytin altinda kalmali
KSIZE=$(stat -c %s build/kernel.bin)
echo "   kernel.bin = $KSIZE bayt (sinir 512000)"
[ "$KSIZE" -le 512000 ] || { echo "HATA: kernel cok buyuk"; exit 1; }

S1SIZE=$(stat -c %s boot/stage1.bin)
[ "$S1SIZE" -le 512 ] || { echo "HATA: stage1.bin 512 bayti asiyor ($S1SIZE)"; exit 1; }

# stage1 diskten 5 sektor (LBA 1..5) okur; 'setup' en cok 6 sektor yazar
S2SIZE=$(stat -c %s boot/stage2.bin)
echo "   stage2.bin = $S2SIZE bayt (sinir 2560)"
[ "$S2SIZE" -le 2560 ] || { echo "HATA: stage2 5 sektore sigmiyor"; exit 1; }

echo "== [6/8] LIVE.BIN (yukleyici + payload) hazirlaniyor =="
python3 - build/live.bin boot/stage1.bin boot/stage2.bin build/kernel.bin "$ISODIR/LIVE.BIN" <<'PY'
import struct, sys

loader_p, s1_p, s2_p, k_p, out_p = sys.argv[1:6]
rd = lambda p: open(p, 'rb').read()
pad = lambda b, n: b + bytes((-len(b)) % n)

loader, s1, s2, k = rd(loader_p), rd(s1_p), rd(s2_p), rd(k_p)
assert len(loader) == 2048

# payload: baslik(512) | stage1 | stage2 | kernel   (hepsi 512'ye yuvarlanir)
off = 512
s1_off = off;  off += len(pad(s1, 512))
s2_off = off;  off += len(pad(s2, 512))
k_off  = off;  off += len(pad(k, 512))

header = struct.pack('<8I', 0x50534753, 1,           # 'SGSP', surum
                     s1_off, len(s1), s2_off, len(s2), k_off, len(k))
payload = pad(header, 512) + pad(s1, 512) + pad(s2, 512) + pad(k, 512)
assert len(payload) == off

boot_file = pad(loader + payload, 2048)              # ISO sektoru (2048) sinirina
sectors = len(boot_file) // 2048 - 1                 # yukleyici sektoru haric
if sectors > 280:                                    # live.asm MAX_SECTORS
    sys.exit("HATA: payload cok buyuk (%d sektor, sinir 280)" % sectors)

open(out_p, 'wb').write(boot_file)
print("   LIVE.BIN = %d bayt (payload %d CD sektoru)" % (len(boot_file), sectors))
PY

echo "== [7/8] ISO olusturuluyor: $ISO =="
# -boot-load-size 4: BIOS yalniz ilk 2048 bayti (yukleyici) yukler; payload'i
# yukleyici kendisi INT 13h ile okur. -boot-info-table: yukleyicinin dosya
# LBA'sini bulmasi icin gerekli.
LOG=$("${MKISO[@]}" -V SIGNUMOS -o "$ISO" \
        -b LIVE.BIN -c BOOT.CAT \
        -no-emul-boot -boot-load-size 4 -boot-info-table \
        "$ISODIR" 2>&1) || { echo "$LOG"; echo "HATA: ISO olusturulamadi"; exit 1; }

echo "== [8/8] Bitti =="
echo ""
echo "Build tamam -> $ISO"
ls -la "$ISO"
