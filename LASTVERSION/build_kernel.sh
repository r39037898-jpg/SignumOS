#!/bin/bash
#
# SignumOS 32-bit cekirdek derleme betigi (ONERI - kendi howToCompile'inla
# karsilastir).
#
# Disk duzeni (stage1/stage2'deki okumalardan cikarildi):
#   LBA 0      : stage1.bin (boot sektoru)
#   LBA 1-5    : stage2.bin (stage1 5 sektor okuyor, <= 2560 bayt)
#   LBA 7..    : kernel.bin (stage2 7'den 1000 sektor okuyor, <= 512000 bayt)
#   LBA 2048.. : FAT16 bolumu (asma!)
#
# Kullanim: ./build_kernel.sh            -> build/ altina uretir
#           IMG=disk.img ./build_kernel.sh -> ayrica imaja yazar (conv=notrunc)
#
set -euo pipefail

CC="${CC:-clang}"
TARGET_TRIPLE="${TARGET_TRIPLE:-i386-unknown-none}"
NASM="${NASM:-nasm}"
LD="${LD:-ld}"
OBJCOPY="${OBJCOPY:-objcopy}"

CFLAGS=(
    -target "$TARGET_TRIPLE"
    -march=i386
    -ffreestanding -fno-stack-protector -fno-builtin
    -fno-pic -fno-pie
    -mno-sse -mno-mmx
    -O2 -c
)

C_SRCS=(
    alloc ata button exec fat16 fb_console framebuffer heap idt keyboard
    marquee pci ac97 irig mouse pcspk pic pit sched string tkx_api div64 kernel_main
)

mkdir -p build
OBJS=()

# kernel_entry.o linker script'te basa alindigi icin once o
$NASM -f elf32 kernel_entry.asm -o build/kernel_entry.o
OBJS+=(build/kernel_entry.o)

for f in "${C_SRCS[@]}"; do
    echo "CC   $f.c"
    "$CC" "${CFLAGS[@]}" "$f.c" -o "build/$f.o"
    OBJS+=("build/$f.o")
done

for f in isr_stubs sched_asm; do
    echo "NASM $f.asm"
    $NASM -f elf32 "$f.asm" -o "build/${f}_asm.o"
    OBJS+=("build/${f}_asm.o")
done

echo "NASM stage1/stage2"
$NASM -f bin stage1.asm -o build/stage1.bin
$NASM -f bin stage2.asm -o build/stage2.bin

echo "LD   kernel.elf"
"$LD" -m elf_i386 -T kernel.ld -nostdlib -o build/kernel.elf "${OBJS[@]}"
"$OBJCOPY" -O binary build/kernel.elf build/kernel.bin

KSIZE=$(stat -c %s build/kernel.bin)
echo "kernel.bin = $KSIZE bayt (sinir: 512000)"
[ "$KSIZE" -le 512000 ] || { echo "HATA: kernel stage2'nin okudugu 1000 sektore sigmiyor" >&2; exit 1; }

S2SIZE=$(stat -c %s build/stage2.bin)
echo "stage2.bin = $S2SIZE bayt (sinir: 2560)"
[ "$S2SIZE" -le 2560 ] || { echo "HATA: stage2 5 sektore sigmiyor" >&2; exit 1; }

if [ -n "${IMG:-}" ]; then
    dd if=build/stage1.bin of="$IMG" bs=512 seek=0 conv=notrunc status=none
    dd if=build/stage2.bin of="$IMG" bs=512 seek=1 conv=notrunc status=none
    dd if=build/kernel.bin of="$IMG" bs=512 seek=7 conv=notrunc status=none
    echo "-> $IMG guncellendi"
fi
