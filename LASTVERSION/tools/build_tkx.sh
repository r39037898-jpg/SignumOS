#!/bin/bash
#
# TKOS - C kaynagindan .tkx uretme (32-bit, TKX v3)
#
# Kullanim: build_tkx.sh <kaynak.c> <cikti.tkx> [stack_size_byte]
#
# Akis:
#   1) clang   : kaynak.c -> prog.o   (i386, freestanding, -fno-pic, SSE/MMX KAPALI)
#   2) ld      : prog.o -> prog.elf   (tkx.ld, base=0x0, -q: relocation'lar korunur)
#   3) objcopy : prog.elf -> prog.body (sadece .text+.rodata+.data, ham byte)
#   4) nm      : _start / _tkx_image_end / _tkx_bss_end sembol degerlerini oku
#   5) mktkx.py: header + body + reloc tablosu -> cikti.tkx
#
# NOT (64-bit'ten fark): 32-bit x86'da RIP-relative adresleme yok. Kod -fno-pic
# ile mutlak adresli uretilir; ld --emit-relocs ile korunan R_386_32 yerleri
# mktkx.py tarafindan tabloya yazilir, exec_load() yukleme adresini ekler.
#
set -euo pipefail

if [ $# -lt 2 ]; then
    echo "Kullanim: $0 <kaynak.c> <cikti.tkx> [stack_size_byte]" >&2
    exit 1
fi

SRC="$1"
OUT="$2"
STACK="${3:-8192}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LD_SCRIPT="$SCRIPT_DIR/tkx.ld"
MKTKX="$SCRIPT_DIR/mktkx.py"

CC="${CC:-clang}"
TARGET_TRIPLE="${TARGET_TRIPLE:-i386-unknown-none}"
LD="${LD:-ld}"
OBJCOPY="${OBJCOPY:-objcopy}"
NM="${NM:-nm}"

# tkx_abi.h / tkx_api.h dizini (varsayilan: ../kernel)
TKX_ABI_DIR="${TKX_ABI_DIR:-$SCRIPT_DIR/../kernel}"

for tool in "$CC" "$LD" "$OBJCOPY" "$NM" python3; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "HATA: '$tool' bulunamadi (PATH'te yok)." >&2
        exit 1
    }
done

#   -target i386-unknown-none : ONEMLI - host mimarisine gore derlemeyi engeller
#   -march=i386 -mno-sse -mno-mmx : SSE/MMX yok; scheduler fxsave/fxrstor YAPMIYOR
#   -fno-pic -fno-pie : mutlak adres; relocation'lari exec_load duzeltir
CFLAGS=(
    -target "$TARGET_TRIPLE"
    -march=i386
    -ffreestanding -fno-stack-protector -fno-builtin
    -fno-pic -fno-pie
    -mno-sse -mno-mmx
    -I "$TKX_ABI_DIR"
    -O2 -c
)

TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

OBJ="$TMPDIR/prog.o"
ELF="$TMPDIR/prog.elf"
BODY="$TMPDIR/prog.body"

echo "[1/5] $CC: $SRC -> prog.o  (-I $TKX_ABI_DIR)"
"$CC" "${CFLAGS[@]}" "$SRC" -o "$OBJ"

echo "[2/5] $LD: prog.o -> prog.elf (base=0x0, --emit-relocs)"
"$LD" -m elf_i386 -T "$LD_SCRIPT" -nostdlib -q -o "$ELF" "$OBJ"

echo "[3/5] $OBJCOPY: prog.elf -> prog.body (.text+.rodata+.data)"
"$OBJCOPY" -O binary -j .text -j .rodata -j .data "$ELF" "$BODY"

echo "[4/5] $NM: sembol degerlerini oku"
ENTRY_OFFSET=$("$NM" "$ELF" | awk '$3=="_start"{print "0x"$1; found=1} END{if(!found) exit 1}') \
    || { echo "HATA: '_start' sembolu bulunamadi - tkx_abi.h icinde tanimli;" >&2
         echo "      '#include \"tkx_abi.h\"' satirinizi kontrol edin." >&2
         exit 1; }
IMAGE_END=$("$NM" "$ELF" | awk '$3=="_tkx_image_end"{print "0x"$1}')
BSS_END=$("$NM" "$ELF"   | awk '$3=="_tkx_bss_end"{print "0x"$1}')
BSS_SIZE=$(( BSS_END - IMAGE_END ))

echo "      entry=$ENTRY_OFFSET image_end=$IMAGE_END bss_end=$BSS_END (bss_size=$BSS_SIZE)"

echo "[5/5] mktkx.py: header + body + relocs -> $OUT"
python3 "$MKTKX" "$BODY" "$OUT" "$ENTRY_OFFSET" "$STACK" "$BSS_SIZE" "$ELF"
