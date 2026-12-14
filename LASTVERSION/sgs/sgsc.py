#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sgsc.py - SignumScript (.sgs) -> SignumOS TKX programi (C kaynagi) cevirici

Kullanim:
    python3 sgsc.py prog.sgs                  # prog.c uretir
    python3 sgsc.py prog.sgs -o cikti.c       # cikti dosyasini sec
    python3 sgsc.py prog.sgs --no-comments    # kaynak satir yorumlarini koyma
    python3 sgsc.py prog.sgs --scroll-keys=up,down,pgup,pgdn,home,end
                                              # LEFT/RIGHT penceresinde PrntScr kaydirma tus kodlari

Uretilen .c dosyasi editor.c / paint.c gibi "#include "tkx_abi.h"" ile baslar,
tkx_main() icerir. Sonrasi mevcut arac zincirinin isi:

    ./build_tkx.sh prog.c PROG.TKX

Python 3.5+ ile calisir (Linux Mint 18.3'un varsayilan python3'u icin
f-string, degisken tip bildirimi vb. KULLANILMADI).

DOSYA DUZENI (yukaridan asagiya ogrenmek icin):
    1) Sozcuk cozucu (lexer)    : metni "token"lara boler
    2) Ayristirici (parser)     : token'lardan agac (AST) kurar
    3) Cevirici (Compiler)      : agactan C kodu uretir
    4) Runtime parcalari        : C'ye gomulen yardimci fonksiyonlar
    5) main()                   : komut satiri
"""
from __future__ import print_function

import os
import re
import struct
import sys
from collections import OrderedDict


class SgsError(Exception):
    def __init__(self, msg, line=0):
        Exception.__init__(self, msg)
        self.msg = msg
        self.line = line


NOTES = []   # kullaniciya sonda gosterilecek bilgi notlari

# INCLUDE: her dosyanin jetonlari satir numarasina dosya_no * FILE_LINE eklenerek isaretlenir
FILE_LINE = 1000000
SRC_FILES = []   # [(ad, [satirlar])]  0 = ana dosya


def locate(line):
    """kodlanmis satir -> (dosya adi, satir no)"""
    fi, ln = divmod(line, FILE_LINE)
    name = SRC_FILES[fi][0] if 0 <= fi < len(SRC_FILES) else '?'
    return name, ln


# ===========================================================================
# 0) SABITLER
# ===========================================================================

# ad -> (bit, isaretli_mi, C tipi)
TYPEINFO = {
    'U8': (8, False, 'uint8_t'),
    'U16': (16, False, 'uint16_t'),
    'U32': (32, False, 'uint32_t'),
    'U64': (64, False, 'uint64_t'),
    'I8': (8, True, 'int8_t'),
    'I16': (16, True, 'int16_t'),
    'I32': (32, True, 'int32_t'),
    'I64': (64, True, 'int64_t'),
    'IG': (64, True, 'int64_t'),
    'chr': (8, False, 'char'),
    'addr': (32, False, 'uint32_t'),
    'FL': (32, False, 'uint32_t'),     # ondalikli: yazilim float'i, bit deseni uint32_t'de tutulur
}
TYPE_NAMES = ('U0',) + tuple(TYPEINFO.keys())


def tname_ty(tname):
    """tip adi -> (bit, isaretli) ya da ondalikli icin 'fl'"""
    return 'fl' if tname == 'FL' else TYPEINFO[tname][:2]


def f32_bits(txt, line=0):
    """ondalikli sayi yazisi -> IEEE-754 tek duyarlikli bit deseni"""
    try:
        return struct.unpack('<I', struct.pack('<f', float(txt)))[0]
    except OverflowError:
        raise SgsError('ondalikli sayi cok buyuk (FL en cok 3.4e38): %s' % txt, line)


def f32_val(bits):
    return struct.unpack('<f', struct.pack('<I', bits))[0]

# PrntScr kaydirmali goruntuleyici (yalniz LEFT/RIGHT penceresi): ok tuslarinin sys_getc() ile
# geldigi kodlar. Cekirdek klavye surucusu bu tuslari asagidaki koda cevirmeli (0xB0-0xB5:
# yazilabilir karakterlerle, CP857 Turkce harflerle ve Ctrl kodlariyla cakismaz).
# Degistirmek icin:  python3 sgsc.py prog.sgs --scroll-keys=up,down,pgup,pgdn,home,end  (0x.. ya da ondalik)
VIEW_KEY_NAMES = ('UP', 'DOWN', 'PGUP', 'PGDN', 'HOME', 'END')
VIEW_KEYS = OrderedDict(zip(VIEW_KEY_NAMES, (0xB0, 0xB1, 0xB2, 0xB3, 0xB4, 0xB5)))

COLORS = OrderedDict([
    ('BLACK', 0), ('NAVY', 1), ('DGREEN', 2), ('DCYAN', 3),
    ('DRED', 4), ('PURPLE', 5), ('BROWN', 6), ('LGRAY', 7),
    ('DGRAY', 8), ('BLUE', 9), ('GREEN', 10), ('CYAN', 11),
    ('RED', 12), ('MAGENTA', 13), ('YELLOW', 14), ('WHITE', 15),
    ('PINK', 16), ('AMBER', 17), ('ORANGE', 18), ('MINT', 19),
    ('OLIVE', 20), ('COPPER', 21), ('STBLUE', 22), ('LILAC', 23),
    ('EMRLD', 24),
])

# Palet RGB degerleri (6 bit, 0-63): kernel_main.c palette[] ile AYNI olmali.
# Yazi/zemin kontrasti (banner, buton) icin kullanilir.
PALETTE = [
    (0, 0, 0), (0, 0, 42), (0, 42, 0), (0, 42, 42),
    (42, 0, 0), (42, 0, 42), (42, 21, 0), (42, 42, 42),
    (21, 21, 21), (21, 21, 63), (0, 50, 8), (0, 45, 45),
    (63, 0, 0), (63, 21, 63), (51, 38, 0), (63, 63, 63),
    (63, 32, 48), (63, 40, 0), (63, 28, 0), (16, 48, 36),
    (32, 32, 0), (48, 24, 8), (17, 32, 44), (44, 36, 52),
    (8, 36, 20),
]


def _rel_lum(rgb6):
    def lin(v):
        c = (v * 255.0 / 63.0) / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = [lin(v) for v in rgb6]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def text_color_for(idx):
    """Zemin renginin uzerinde okunacak yazi rengi: 15 (beyaz) ya da 0 (siyah)."""
    if idx < 0 or idx >= len(PALETTE):
        return 0
    lum = _rel_lum(PALETTE[idx])
    white = 1.05 / (lum + 0.05)
    black = (lum + 0.05) / 0.05
    return 15 if white > black else 0

KEYWORDS = set(['PUTS', 'ADD', 'SUB', 'MUL', 'DIV', 'AND', 'OR', 'XOR', 'NOT', 'flush', 'if', 'elsif',
                'else', 'while', 'until', 'for', 'return', 'goto', 'Sound', 'class', 'common', 'INCLUDE'])

# SysCmd: sistem kabuguna gonderilebilen komutlar (kernel_main.c kernel_syscmd ile AYNI)
SYSCMD_BG = ('alloc', 'free', 'write', 'write2', 'rm', 'rm2', 'mkdir', 'mkdir2', 'mov', 'cpy')
SYSCMD_FG = ('help', 'mem', 'heap', 'tasks', 'play', 'ls', 'ls2', 'cat', 'cat2', 'cd', 'cd2')
SYSCMD_EXEC = ('exec', 'exec2')
SYSCMD_MAXLEN = 127


def syscmd_class(txt):
    """kernel_main.c sc_classify ile AYNI olmali.
    'bg' (arka plan) | 'fg' (kabuk gorunur, 5 sn) | 'audio' (kabuk gorunur, ses bitince doner)
    | 'exec' (bir daha donmez) | None (desteklenmiyor)"""
    parts = txt.split(None, 1)
    word = parts[0] if parts else ''
    arg = parts[1].strip() if len(parts) > 1 else ''
    if word in SYSCMD_BG:
        return 'bg'
    if word in SYSCMD_FG:
        return 'fg'
    if word in SYSCMD_EXEC:
        return 'exec'
    if word in ('wav_play', 'wav_play2'):
        return 'audio' if arg else None
    if word == 'irig':
        if arg == 'live':
            return 'exec'
        if arg == 'stop':
            return 'bg'
        if arg in ('status', 'test'):
            return 'fg'
        if arg == '' or arg[0].isdigit():
            return 'audio'
        return None
    if word == 'ac97':
        if arg == '':
            return 'fg'
        if arg.startswith('vol') or arg.startswith('tone'):
            return 'bg'
        return None
    return None

# Nota sabitleri (Sound bloklari icin): C1-A6, diyezler dahil
NOTE_SEMI = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
NOTE_RE = re.compile(r'^([A-G])(#|S)?([0-9]+)$')


def note_freq(name, line):
    """'D5', 'C#4', 'CS4' -> Hz (eşit tamperament, A4 = 440). Aralik: C1..A6."""
    m = NOTE_RE.match(name)
    if not m:
        raise SgsError("gecersiz nota: '%s' (ornek: C4, F#3, A5, rest)" % name, line)
    letter, sharp, octv = m.group(1), m.group(2), int(m.group(3))
    semi = NOTE_SEMI[letter] + (1 if sharp else 0)
    midi = 12 * (octv + 1) + semi
    if midi < 24 or midi > 93:            # C1 = 24, A6 = 93
        raise SgsError("nota '%s' desteklenen aralikta degil (C1-A6)" % name, line)
    return int(round(440.0 * 2 ** ((midi - 69) / 12.0)))

C_RESERVED = set("""auto break case char const continue default do double else
enum extern float for goto if inline int long register restrict return short
signed sizeof static struct switch typedef union unsigned void volatile while
bool true false NULL size_t uint8_t uint16_t uint32_t uint64_t int8_t int16_t
int32_t int64_t uintptr_t intptr_t main tkx_main _start asm linux unix i386
""".split())
C_PREFIXES = ('sys_', 'sgs_', 'SGS_', 'tkos_', 'TKOS_', 'g_tkos', 'fat16_',
              'FAT16_', 'FAT_', 'tkx_')

# Turkce harfler -> SignumOS kodlamasi (CP857 kod noktalari; font.h / charset.h ile ayni)
TR_CP857 = {
    ord(u'\u00c7'): 0x80, ord(u'\u00fc'): 0x81, ord(u'\u00e7'): 0x87,
    ord(u'\u0131'): 0x8D, ord(u'\u00f6'): 0x94, ord(u'\u0130'): 0x98,
    ord(u'\u00d6'): 0x99, ord(u'\u00dc'): 0x9A, ord(u'\u015e'): 0x9E,
    ord(u'\u015f'): 0x9F, ord(u'\u011e'): 0xA6, ord(u'\u011f'): 0xA7,
}


# ===========================================================================
# 1) SOZCUK COZUCU (LEXER)
# ===========================================================================

class Tok(object):
    __slots__ = ('kind', 'val', 'line')

    def __init__(self, kind, val, line):
        self.kind = kind    # id num str mark handle op eof
        self.val = val
        self.line = line

    def __repr__(self):
        return 'Tok(%s,%r,%d)' % (self.kind, self.val, self.line)


IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
FNAME_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z0-9_]+')   # KIIKII.WAV (tirnaksiz dosya adi)
NUM_RE = re.compile(r'0[xX][0-9a-fA-F]+|0[bB][01]+|[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')
SIMPLE_ESC = {'n': 10, 't': 9, 'r': 13, '"': 34, '\\': 92, "'": 39}


def lex(src):
    toks = []
    i = 0
    n = len(src)
    line = 1
    folded = 0
    while i < n:
        c = src[i]
        if c == '\n':
            line += 1
            i += 1
            continue
        if c in ' \t\r\f\v\ufeff':
            i += 1
            continue
        two = src[i:i + 2]

        # ELVES yorumu:  //yorum//   (kapanis // yoksa satir sonuna kadar)
        if two == '//':
            j = src.find('//', i + 2)
            k = src.find('\n', i + 2)
            if k == -1:
                k = n
            i = (j + 2) if (j != -1 and j < k) else k
            continue
        if two == '/*':
            j = src.find('*/', i + 2)
            if j == -1:
                raise SgsError('/* yorumu kapatilmamis', line)
            line += src.count('\n', i, j)
            i = j + 2
            continue

        if c == '"':
            j = i + 1
            buf = bytearray()
            while True:
                if j >= n or src[j] == '\n':
                    raise SgsError('metin kapatilmamis (" eksik)', line)
                ch = src[j]
                if ch == '"':
                    j += 1
                    break
                if ch == '\\':
                    j += 1
                    if j >= n:
                        raise SgsError('metin kapatilmamis', line)
                    e = src[j]
                    if '0' <= e <= '9':      # \00  \27  ondalik kod
                        k = j
                        while k < n and k < j + 3 and '0' <= src[k] <= '9':
                            k += 1
                        val = int(src[j:k])
                        if val > 255:
                            raise SgsError('kacis kodu 255\'ten buyuk: \\%s' % src[j:k], line)
                        buf.append(val)
                        j = k
                        continue
                    if e in SIMPLE_ESC:
                        buf.append(SIMPLE_ESC[e])
                        j += 1
                        continue
                    raise SgsError('bilinmeyen kacis dizisi: \\%s' % e, line)
                o = ord(ch)
                if o > 127:
                    code = TR_CP857.get(o)
                    if code is None:         # fontta olmayan karakter
                        folded += 1
                        code = ord('?')
                    buf.append(code)
                else:
                    buf.append(o)
                j += 1
            toks.append(Tok('str', bytes(buf), line))
            i = j
            continue

        if c == "'":
            raise SgsError("tek tirnak (') kullanilamaz: tek karakterler dahil her sey "
                           "cift tirnakla yazilir", line)

        if '0' <= c <= '9':
            m = NUM_RE.match(src, i)
            txt = m.group(0)
            is_fl = txt[:2].lower() != '0x' and ('.' in txt or 'e' in txt or 'E' in txt)
            j = m.end()
            if j < n and (src[j].isalpha() or src[j] == '_'):
                raise SgsError('gecersiz sayi: %s' % src[i:j + 1], line)
            if txt[:2].lower() == '0b' and j < n and src[j].isdigit():
                raise SgsError('gecersiz ikilik (binary) sayi: %s (yalnizca 0 ve 1 yazilir)' % src[i:j + 1], line)
            if not is_fl and int(txt, 0) >= (1 << 64):
                raise SgsError('sayi cok buyuk (en cok 64 bit): %s' % txt, line)
            toks.append(Tok('fnum' if is_fl else 'num', txt, line))
            i = j
            continue

        if ('a' <= c <= 'z') or ('A' <= c <= 'Z') or c == '_':
            fm = FNAME_RE.match(src, i)
            if fm:                    # tirnaksiz dosya adi -> metin (str) token'i
                toks.append(Tok('str', fm.group(0).encode('latin-1'), line))
                i = fm.end()
                continue
            m = IDENT_RE.match(src, i)
            word = m.group(0)
            j = m.end()
            # diyezli nota: C#4  (tek harf A-G, '#', rakam) -> tek 'id'
            if len(word) == 1 and word in 'ABCDEFG' and src[j:j + 1] == '#' \
                    and src[j + 1:j + 2].isdigit():
                k = j + 1
                while k < n and src[k].isdigit():
                    k += 1
                word = word + src[j:k]
                j = k
            toks.append(Tok('id', word, line))
            i = j
            continue

        if c == '#':
            if i + 1 < n and src[i + 1].isalpha():
                toks.append(Tok('mark', src[i + 1].lower(), line))
                i += 2
                continue
            raise SgsError("'#' den sonra tur harfi bekleniyordu (#s #i)", line)

        if c == '@':
            m = IDENT_RE.match(src, i + 1)
            if not m:
                raise SgsError("'@' den sonra dosya adi bekleniyordu", line)
            toks.append(Tok('handle', m.group(0), line))
            i = m.end()
            continue

        if src.startswith('+++', i):
            toks.append(Tok('op', '+++', line))
            i += 3
            continue
        if two in ('==', '!=', '<=', '>=', '**', '::'):
            toks.append(Tok('op', two, line))
            i += 2
            continue
        if two in ('&&', '||'):
            raise SgsError("'%s' bu dilde yok; sartlari ic ice if ile yazin (bit islemleri icin AND OR XOR NOT)" % two, line)
        if c == '=':
            raise SgsError("'=' ile atama yok; PUTS kullanin (ornek: PUTS a, 5;)", line)
        if c in '+-*/(){}[],;<>!&':
            toks.append(Tok('op', c, line))
            i += 1
            continue

        raise SgsError('beklenmeyen karakter: %r' % c, line)

    toks.append(Tok('eof', None, line))
    if folded:
        NOTES.append('%d karakter yazi tipinde yok, ? ile degistirildi (Turkce harfler desteklenir).' % folded)
    return toks


# ===========================================================================
# 2) AYRISTIRICI (PARSER)
# ===========================================================================

class Node(object):
    def __init__(self, kind, line, **kw):
        self.kind = kind
        self.line = line
        self.__dict__.update(kw)


class Parser(object):
    def __init__(self, toks):
        self.t = toks
        self.p = 0
        self.structs = {}      # class/common adi -> 'class' | 'common'

    # ---- yardimcilar ----
    def peek(self, k=0):
        idx = self.p + k
        if idx >= len(self.t):
            idx = len(self.t) - 1
        return self.t[idx]

    def next(self):
        tok = self.t[self.p]
        if tok.kind != 'eof':
            self.p += 1
        return tok

    def is_op(self, val, k=0):
        t = self.peek(k)
        return t.kind == 'op' and t.val == val

    def accept_op(self, val):
        if self.is_op(val):
            self.next()
            return True
        return False

    def expect_op(self, val):
        t = self.peek()
        if t.kind == 'op' and t.val == val:
            return self.next()
        got = 'dosya sonu' if t.kind == 'eof' else repr(t.val)
        raise SgsError("'%s' bekleniyordu, bulunan: %s" % (val, got), t.line)

    def expect_id(self, what='isim'):
        t = self.peek()
        if t.kind != 'id':
            raise SgsError('%s bekleniyordu' % what, t.line)
        return self.next()

    # ---- program ----
    def parse_program(self):
        items = []
        while self.peek().kind != 'eof':
            it = self.parse_item()
            if it is not None:
                items.append(it)
        return items

    def parse_item(self):
        t = self.peek()
        if (t.kind == 'id' and t.val in TYPE_NAMES and
                self.peek(1).kind == 'id' and self.is_op('(', 2)):
            return self.parse_func()
        return self.parse_statement()

    def parse_func(self):
        ret = self.next()
        name = self.next()
        self.expect_op('(')
        params = []
        if not self.is_op(')'):
            while True:
                tt = self.expect_id('parametre tipi')
                if tt.val not in TYPE_NAMES or tt.val == 'U0':
                    raise SgsError('gecersiz parametre tipi: %s' % tt.val, tt.line)
                pn = self.expect_id('parametre adi')
                params.append((tt.val, pn.val))
                if not self.accept_op(','):
                    break
        self.expect_op(')')
        body = self.parse_block()
        return Node('func', ret.line, ret=ret.val, name=name.val, params=params, body=body)

    def parse_block(self):
        self.expect_op('{')
        stmts = []
        while not self.is_op('}'):
            if self.peek().kind == 'eof':
                raise SgsError("'}' eksik (blok kapatilmamis)", self.peek().line)
            s = self.parse_statement()
            if s is not None:
                stmts.append(s)
        self.expect_op('}')
        return stmts

    # ---- deyimler ----
    def parse_decl(self):
        t = self.next()
        name = self.expect_id('degisken adi')
        dims = []
        while self.accept_op('['):
            nt = self.peek()
            if nt.kind != 'num':
                raise SgsError('dizi boyutu sayi olmali', nt.line)
            self.next()
            dims.append(int(nt.val, 0))
            self.expect_op(']')
        init = None
        if t.val in self.structs:
            if dims:
                raise SgsError('%s %s: class/common dizisi desteklenmiyor' % (t.val, name.val), name.line)
        elif self.is_op('{'):
            init = self.parse_arrlit()
        self.expect_op(';')
        return Node('decl', t.line, tname=t.val, name=name.val, dims=dims, init=init)

    def parse_structdef(self):
        """class ADI { U16 a; U8 b[4]; };   (C struct)   |   common ADI { ... };   (C union)"""
        t = self.next()
        name = self.expect_id('veri yapisi adi')
        if name.val in TYPE_NAMES or name.val in COLORS or name.val in KEYWORDS or name.val in self.structs:
            raise SgsError("'%s' veri yapisi adi olamaz (ayrilmis ya da zaten tanimli)" % name.val, name.line)
        self.expect_op('{')
        fields = []
        while not self.is_op('}'):
            if self.peek().kind == 'eof':
                raise SgsError("'}' eksik (%s kapatilmamis)" % t.val, self.peek().line)
            tt = self.expect_id('alan tipi')
            if tt.val not in TYPEINFO:
                raise SgsError("%s icinde gecersiz alan tipi: %s (U8 U16 U32 U64 I8..I64 IG chr addr FL)" %
                               (t.val, tt.val), tt.line)
            fn = self.expect_id('alan adi')
            dims = []
            while self.accept_op('['):
                nt = self.peek()
                if nt.kind != 'num':
                    raise SgsError('dizi boyutu sayi olmali', nt.line)
                self.next()
                dims.append(int(nt.val, 0))
                self.expect_op(']')
            if any(f[1] == fn.val for f in fields):
                raise SgsError("'%s' alani %s icinde iki kez yazilmis" % (fn.val, name.val), fn.line)
            fields.append((tt.val, fn.val, dims, fn.line))
            self.expect_op(';')
        self.expect_op('}')
        self.accept_op(';')
        if not fields:
            raise SgsError('%s %s bos olamaz' % (t.val, name.val), t.line)
        self.structs[name.val] = t.val
        return Node('structdef', t.line, skind=t.val, name=name.val, fields=fields)

    def parse_member(self, base_tok):
        """isim::alan  ->  birlesik adli degisken ('isim::alan'), ardindan alan dizisi indisi olabilir"""
        self.expect_op('::')
        fld = self.expect_id('alan adi')
        return base_tok.val + '::' + fld.val

    def parse_sound(self):
        """Sound isim[] { {D5, 1000}, {rest, 400}, end };"""
        t = self.next()
        name = self.expect_id('Sound adi')
        self.expect_op('[')
        self.expect_op(']')
        self.expect_op('{')
        notes = []
        ended = False
        while not self.is_op('}'):
            tk = self.peek()
            if tk.kind == 'eof':
                raise SgsError("'}' eksik (Sound kapatilmamis)", tk.line)
            if ended:
                raise SgsError("'end' Sound'un son satiri olmali", tk.line)
            if tk.kind == 'id' and tk.val == 'end':
                self.next()
                self.accept_op(',')
                ended = True
                continue
            self.expect_op('{')
            nt = self.expect_id('nota (ornek: C4, F#3) ya da rest')
            self.expect_op(',')
            dt = self.peek()
            if dt.kind != 'num' or '.' in dt.val:
                raise SgsError('sure milisaniye cinsinden tam sayi olmali', dt.line)
            self.next()
            dur = int(dt.val, 0)
            if dur < 1:
                raise SgsError('sure en az 1 ms olmali', dt.line)
            self.expect_op('}')
            if nt.val in ('rest', 'REST'):
                hz = 0
            else:
                hz = note_freq(nt.val, nt.line)
            notes.append((hz, dur))
            if not self.accept_op(','):
                if not (self.is_op('}') or
                        (self.peek().kind == 'id' and self.peek().val == 'end')):
                    raise SgsError("',' ya da 'end' bekleniyordu", self.peek().line)
        self.expect_op('}')
        self.expect_op(';')
        if not notes:
            raise SgsError("Sound '%s' bos: en az bir nota (ya da rest) yazin" % name.val, t.line)
        return Node('sound', t.line, name=name.val, notes=notes)

    def parse_statement(self):
        t = self.peek()
        if t.kind == 'op' and t.val == ';':
            self.next()
            return None
        if t.kind != 'id':
            raise SgsError('deyim bekleniyordu, bulunan: %r' % (t.val,), t.line)
        v = t.val
        if v in TYPE_NAMES:
            return self.parse_decl()
        if v in ('class', 'common') and self.peek(1).kind == 'id' and self.is_op('{', 2):
            return self.parse_structdef()
        if v in self.structs and self.peek(1).kind == 'id' and not self.is_op('(', 2):
            return self.parse_decl()
        if v == 'Sound':
            return self.parse_sound()
        if v == 'if':
            return self.parse_if()
        if v in ('while', 'until'):
            self.next()
            self.expect_op('(')
            cond = self.parse_expr()
            self.expect_op(')')
            body = self.parse_block()
            return Node(v, t.line, cond=cond, body=body)
        if v == 'for':
            return self.parse_for()
        if v == 'return':
            self.next()
            val = None
            if not self.is_op(';'):
                val = self.parse_expr()
            self.expect_op(';')
            return Node('return', t.line, value=val)
        if v == 'goto':
            return self.parse_goto()
        if v in ('elsif', 'else'):
            raise SgsError("'%s' bir if blogundan sonra gelmeli" % v, t.line)
        n = self.parse_simple()
        self.expect_op(';')
        return n

    def parse_if(self):
        t = self.next()
        conds = []
        self.expect_op('(')
        c = self.parse_expr()
        self.expect_op(')')
        conds.append((c, self.parse_block()))
        els = None
        while True:
            nt = self.peek()
            if nt.kind == 'id' and nt.val == 'elsif':
                self.next()
                self.expect_op('(')
                c = self.parse_expr()
                self.expect_op(')')
                conds.append((c, self.parse_block()))
            elif nt.kind == 'id' and nt.val == 'else':
                self.next()
                els = self.parse_block()
                break
            else:
                break
        return Node('if', t.line, conds=conds, els=els)

    def parse_for(self):
        t = self.next()
        self.expect_op('(')
        init = self.parse_simple()
        self.expect_op(';')
        cond = self.parse_expr()
        self.expect_op(';')
        step = self.parse_simple()
        self.accept_op(';')          # ELVES: n+++;)  -> adimin kendi ';' i
        self.expect_op(')')
        body = self.parse_block()
        return Node('for', t.line, init=init, cond=cond, step=step, body=body)

    def parse_goto(self):
        t = self.next()
        what = self.expect_id("'st' ya da 'f'")
        if what.val == 'st':
            nt = self.peek()
            if nt.kind != 'num' or nt.val not in ('0', '00'):
                raise SgsError('goto st 0; (sonsuz bekle) ya da goto st 00; (bitir) yazin', t.line)
            self.next()
            self.expect_op(';')
            return Node('goto', t.line, mode='st0' if nt.val == '0' else 'st00')
        if what.val == 'f':
            raise SgsError('goto f ... SignumOS surumunde desteklenmiyor', t.line)
        raise SgsError("goto'dan sonra 'st' ya da 'f' bekleniyordu", t.line)

    def parse_simple(self):
        """';' OLMAYAN tek deyim: PUTS/ADD/.../flush/arttirma/cagri (for icinde de kullanilir)"""
        t = self.peek()
        if t.kind != 'id':
            raise SgsError('deyim bekleniyordu', t.line)
        v = t.val
        if v == 'NOT' and not self.is_op('(', 1):
            self.next()
            return Node('bitnot', t.line, target=self.parse_target())
        if v in ('PUTS', 'ADD', 'SUB', 'MUL', 'DIV') or \
                (v in ('AND', 'OR', 'XOR') and not self.is_op('(', 1)):
            self.next()
            target = self.parse_target()
            self.expect_op(',')
            if v == 'PUTS':
                value = self.parse_value()
                return Node('puts', t.line, target=target, value=value)
            value = self.parse_expr()
            return Node('arith', t.line, op=v, target=target, value=value)
        if v == 'flush':
            self.next()
            return Node('flush', t.line, target=self.parse_target())
        if self.is_op('(', 1):
            call = self.parse_primary()
            return Node('callstmt', t.line, call=call)
        target = self.parse_target()
        if self.accept_op('+++'):
            return Node('incr', t.line, target=target)
        if self.accept_op('**'):
            return Node('square', t.line, target=target)
        raise SgsError("'+++' ya da '**' bekleniyordu (ya da bir komut cagrisi)", t.line)

    def parse_target(self):
        t = self.peek()
        if self.is_op('*'):
            self.next()
            nm = self.expect_id('isaretci adi')
            return Node('ptrset', t.line, name=nm.val)
        if self.is_op('['):
            return self.parse_deref()
        if t.kind != 'id':
            raise SgsError('hedef degisken bekleniyordu', t.line)
        self.next()
        nm = t.val
        if self.is_op('::'):
            nm = self.parse_member(t)
        if self.is_op('['):
            idx = []
            while self.accept_op('['):
                idx.append(self.parse_expr())
                self.expect_op(']')
            return Node('index', t.line, name=nm, idx=idx)
        return Node('var', t.line, name=nm)

    def parse_deref(self):
        t = self.next()   # [
        nm = self.expect_id('isaretci adi')
        tname = 'U8'
        if self.accept_op(','):
            tt = self.expect_id('tip')
            if tt.val not in TYPEINFO or tt.val == 'chr':
                raise SgsError('gecersiz tip: %s' % tt.val, tt.line)
            tname = tt.val
        self.expect_op(']')
        return Node('deref', t.line, name=nm.val, tname=tname)

    def parse_value(self):
        if self.is_op('{'):
            return self.parse_arrlit()
        return self.parse_expr()

    def parse_arrlit(self):
        t = self.expect_op('{')
        items = []
        while not self.is_op('}'):
            if self.is_op('{'):
                items.append(self.parse_arrlit())
            else:
                items.append(self.parse_expr())
            if not self.accept_op(','):
                break
        self.expect_op('}')
        return Node('arrlit', t.line, items=items)

    # ---- ifadeler ----
    def parse_expr(self):
        return self.parse_cmp()

    def parse_cmp(self):
        l = self.parse_add()
        while self.peek().kind == 'op' and self.peek().val in ('==', '!=', '<', '>', '<=', '>='):
            op = self.next()
            r = self.parse_add()
            l = Node('bin', op.line, op=op.val, l=l, r=r)
        return l

    def parse_add(self):
        l = self.parse_mul()
        while self.peek().kind == 'op' and self.peek().val in ('+', '-'):
            op = self.next()
            r = self.parse_mul()
            l = Node('bin', op.line, op=op.val, l=l, r=r)
        return l

    def parse_mul(self):
        l = self.parse_unary()
        while self.peek().kind == 'op' and self.peek().val in ('*', '/'):
            op = self.next()
            r = self.parse_unary()
            l = Node('bin', op.line, op=op.val, l=l, r=r)
        return l

    def parse_unary(self):
        t = self.peek()
        if t.kind == 'op' and t.val in ('!', '-', '&'):
            self.next()
            e = self.parse_unary()
            return Node('un', t.line, op=t.val, e=e)
        return self.parse_primary()

    def parse_primary(self):
        t = self.peek()
        if t.kind == 'num':
            self.next()
            v = int(t.val, 0)
            raw = ('0x%X' % v) if t.val[:2].lower() == '0b' else t.val
            return Node('num', t.line, value=v, raw=raw)
        if t.kind == 'fnum':
            self.next()
            return Node('fnum', t.line, bits=f32_bits(t.val, t.line), raw=t.val)
        if t.kind == 'str':
            self.next()
            return Node('str', t.line, val=t.val)
        if t.kind == 'handle':
            self.next()
            return Node('handle', t.line, name=t.val)
        if t.kind == 'op' and t.val == '(':
            self.next()
            e = self.parse_expr()
            self.expect_op(')')
            return e
        if t.kind == 'op' and t.val == '[':
            return self.parse_deref()
        if t.kind == 'id':
            self.next()
            if self.is_op('('):
                return self.parse_call(t)
            if t.val in COLORS:
                v = COLORS[t.val]
                return Node('num', t.line, value=v, raw='%d /* %s */' % (v, t.val))
            nm = t.val
            if self.is_op('::'):
                nm = self.parse_member(t)
            if self.is_op('['):
                idx = []
                while self.accept_op('['):
                    idx.append(self.parse_expr())
                    self.expect_op(']')
                return Node('index', t.line, name=nm, idx=idx)
            return Node('var', t.line, name=nm)
        got = 'dosya sonu' if t.kind == 'eof' else repr(t.val)
        raise SgsError('ifade bekleniyordu, bulunan: %s' % got, t.line)

    def parse_call(self, nametok):
        self.expect_op('(')
        args = []
        if not self.is_op(')'):
            while True:
                args.append(self.parse_arg())
                if not self.accept_op(','):
                    break
        self.expect_op(')')
        return Node('call', nametok.line, name=nametok.val, args=args)

    def parse_arg(self):
        """arguman:  #s degisken  |  #i, degisken (tek parametre biciimi)  |  @dosya  |  ifade"""
        t = self.peek()
        if t.kind == 'id' and t.val in ('FILE', 'FILE2'):
            nt = self.peek(1)
            if nt.kind in ('str', 'mark') or (nt.kind == 'id' and not self.is_op('(', 2)):
                self.next()                      # there(FILE "NOT.TXT", ...) : diskte dosya var mi
                if self.peek().kind == 'mark':
                    self.next()
                    self.accept_op(',')
                return Node('arg', t.line, mark='file1' if t.val == 'FILE' else 'file2',
                            expr=self.parse_expr())
        if t.kind == 'mark':
            self.next()
            self.accept_op(',')      # msgv(#i, b)  : tek parametrede # ile degisken arasi virgul
            return Node('arg', t.line, mark=t.val, expr=self.parse_expr())
        if t.kind == 'handle':
            self.next()
            return Node('arg', t.line, mark=None, expr=Node('handle', t.line, name=t.val))
        return Node('arg', t.line, mark=None, expr=self.parse_expr())


# ===========================================================================
# 3) C KODU URETEN CEVIRICI
# ===========================================================================

def c_string(b):
    out = []
    for ch in b:
        if ch == 34:
            out.append('\\"')
        elif ch == 92:
            out.append('\\\\')
        elif ch == 10:
            out.append('\\n')
        elif ch == 9:
            out.append('\\t')
        elif ch == 13:
            out.append('\\r')
        elif 32 <= ch < 127:
            out.append(chr(ch))
        else:
            out.append('\\%03o' % ch)
    return '"' + ''.join(out).replace('??', '?\\?') + '"'


def c_char(ch):
    if ch == 39:
        return "'\\''"
    if ch == 92:
        return "'\\\\'"
    if ch == 10:
        return "'\\n'"
    if ch == 9:
        return "'\\t'"
    if ch == 13:
        return "'\\r'"
    if 32 <= ch < 127:
        return "'%s'" % chr(ch)
    return "'\\%03o'" % ch


def unparen(s):
    """(a == b) -> a == b   (tirnak icindeki parantezlere dikkat ederek)"""
    if len(s) < 2 or s[0] != '(' or s[-1] != ')':
        return s
    depth = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n and s[i] != q:
                if s[i] == '\\':
                    i += 1
                i += 1
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0 and i < n - 1:
                return s
        i += 1
    return s[1:-1]


def sub1(code):
    if re.match(r'^[A-Za-z_]\w*$', code):
        return code + ' - 1'
    return '(%s) - 1' % code


def promote(t):
    return (32, True) if t[0] < 32 else t


def common(a, b):
    a = promote(a)
    b = promote(b)
    bits = max(a[0], b[0])
    if a[0] == b[0]:
        sg = a[1] and b[1]
    elif a[0] > b[0]:
        sg = a[1]
    else:
        sg = b[1]
    return (bits, sg)


def num_type(v):
    if v < 2 ** 31:
        return (32, True)
    if v < 2 ** 32:
        return (32, False)
    return (64, False)


class Sym(object):
    def __init__(self, name, tname, dims, cname, line):
        self.name = name
        self.tname = tname
        self.dims = dims
        self.cname = cname
        self.line = line

    @property
    def is_array(self):
        return len(self.dims) > 0

    @property
    def is_chr_array(self):
        return self.tname == 'chr' and len(self.dims) == 1

    @property
    def is_chr(self):
        return self.tname == 'chr'

    def ty(self):
        return tname_ty(self.tname)


class Func(object):
    def __init__(self, name, ret, params, cname):
        self.name = name
        self.ret = ret
        self.params = params       # [(tname, Sym)]
        self.cname = cname


STR_FUNCS = ('up_str', 'str', 'getchar', 'type_str', 'left_str', 'right_str', 'add_str', 'FileSize')


class Compiler(object):
    def __init__(self, items, src_lines, fname, comments=True):
        self.items = items
        self.src_lines = src_lines
        self.fname = fname
        self.comments = comments
        self.syms = OrderedDict()
        self.structdefs = OrderedDict()   # class/common adi -> structdef Node
        self.structvars = OrderedDict()   # ornek adi -> (tip adi, C adi)
        self.funcs = OrderedDict()
        self.handles = OrderedDict()
        self.init_of = {}            # Sym -> decl init
        self.cnames = set()
        self.used = set()
        self.buf = []
        self.ind = 1
        self.cur_func = None
        self.calls = {}
        self.app_mode = 'shell'
        self.app_win = None          # 0 = LEFT, 1 = RIGHT penceresinde calisan program
        self.app_dynamic = False     # baslik/renk degisken mi (app satiri yerinde calisir)
        self.app_title_var = None
        self.app_color_kind = None   # None | 'num' | 'str'
        self.app_color_sym = None
        self.app_color_code = None
        self.app_pre = []
        self.app_color = None        # app("..", RENK) banner rengi (None = varsayilan yesil)
        self.sounds = OrderedDict()  # isim -> (cname, notalar)
        self.buttons = OrderedDict() # isim -> slot numarasi
        self.datas = OrderedDict()   # Add_Data grafik adlari -> slot numarasi
        self.txt_sites = []          # TXT_Auto cagri yerleri: (fonksiyon C adi)
        self.uses_txt = False
        self.app_title = None
        self.app_node = None
        self.uses_beep = False
        self.func_text = []
        self.protos = []
        self.last_comment = 0

    # ---------------------------------------------------------------- yardimci
    def err(self, n, msg):
        line = n if isinstance(n, int) else n.line
        raise SgsError(msg, line)

    def emit(self, s):
        self.buf.append('    ' * self.ind + s)

    def use(self, name):
        self.used.add(name)

    def mkc(self, name):
        c = name
        if (c in C_RESERVED or c.startswith(C_PREFIXES) or c in self.cnames):
            c = c + '_'
            while c in C_RESERVED or c in self.cnames:
                c += '_'
        self.cnames.add(c)
        return c

    def src_comment(self, line):
        if not self.comments or line == self.last_comment:
            return
        fi, ln = divmod(line, FILE_LINE)
        lines_ = SRC_FILES[fi][1] if 0 <= fi < len(SRC_FILES) else self.src_lines
        if 1 <= ln <= len(lines_):
            txt = lines_[ln - 1].strip().replace('*/', '* /')
            if len(txt) > 90:
                txt = txt[:87] + '...'
            self.emit('/* %s%d: %s */' % ('' if fi == 0 else SRC_FILES[fi][0] + ':', ln, txt))
            self.last_comment = line

    # ---------------------------------------------------------------- toplama
    def declare_sym(self, name, tname, dims, line, is_param=False):
        if name in COLORS or name in KEYWORDS or name in TYPE_NAMES:
            self.err(line, "'%s' ayrilmis bir kelime, degisken adi olamaz" % name)
        if name in self.syms:
            if is_param or self.syms[name].is_param:
                self.err(line, "'%s' zaten tanimli (ELVES'te her degisken globaldir, "
                               "fonksiyon parametreleri dahil; ayni ad iki kez olamaz)" % name)
            self.err(line, "'%s' zaten tanimli (ilk tanim: satir %d)" % (name, self.syms[name].line % FILE_LINE))
        if name in self.funcs:
            self.err(line, "'%s' bir fonksiyon adi olarak zaten kullaniliyor" % name)
        if name in self.sounds:
            self.err(line, "'%s' bir Sound adi olarak zaten kullaniliyor" % name)
        if name in self.structvars or name in self.structdefs:
            self.err(line, "'%s' bir class/common adi ya da ornegi olarak zaten kullaniliyor" % name)
        if tname == 'U0':
            self.err(line, 'U0 degisken tipi olamaz (sadece fonksiyon donus tipi)')
        if tname == 'chr' and len(dims) > 1:
            self.err(line, 'chr dizisi tek boyutlu olmali')
        for d in dims:
            if d < 1:
                self.err(line, 'dizi boyutu en az 1 olmali')
        s = Sym(name, tname, dims, self.mkc(name), line)
        s.is_param = is_param
        self.syms[name] = s
        return s

    def collect(self):
        for it in self.items:
            if it.kind == 'func':
                self.declare_func(it)
        for it in self.items:
            self.walk_decls(it)

    def declare_func(self, f):
        if f.name in self.funcs:
            self.err(f, "'%s' fonksiyonu zaten tanimli" % f.name)
        if f.name in KEYWORDS or f.name in TYPE_NAMES or f.name in COLORS or \
                f.name == 'app' or hasattr(self, 'b_' + f.name) or f.name in STR_FUNCS:
            self.err(f, "'%s' yerlesik bir ad, fonksiyon adi olamaz" % f.name)
        if f.ret in ('chr',) :
            pass
        params = []
        for tn, pn in f.params:
            s = self.declare_sym(pn, tn, [], f.line, is_param=True)
            params.append((tn, s))
        self.funcs[f.name] = Func(f.name, f.ret, params, self.mkc(f.name))

    def declare_sound(self, n):
        nm = n.name
        if nm in COLORS or nm in KEYWORDS or nm in TYPE_NAMES:
            self.err(n, "'%s' ayrilmis bir kelime, Sound adi olamaz" % nm)
        if nm in self.syms or nm in self.funcs or nm in self.sounds:
            self.err(n, "'%s' zaten tanimli (degisken/fonksiyon/Sound adlari ortak)" % nm)
        self.sounds[nm] = (self.mkc('sgs_snd_' + nm), n.notes)

    def walk_decls(self, n):
        if n is None:
            return
        k = n.kind
        if k == 'sound':
            self.declare_sound(n)
        elif k == 'structdef':
            if n.name in self.syms or n.name in self.funcs or n.name in self.sounds:
                self.err(n, "'%s' zaten baska bir sey olarak tanimli" % n.name)
            self.structdefs[n.name] = n
        elif k == 'decl' and n.tname in self.structdefs:
            self.declare_structvar(n)
        elif k == 'decl':
            s = self.declare_sym(n.name, n.tname, n.dims, n.line)
            if n.init is not None:
                self.init_of[s.name] = n.init
        elif k == 'func':
            for st in n.body:
                self.walk_decls(st)
        elif k == 'if':
            for c, blk in n.conds:
                for st in blk:
                    self.walk_decls(st)
            if n.els:
                for st in n.els:
                    self.walk_decls(st)
        elif k in ('while', 'until', 'for'):
            for st in n.body:
                self.walk_decls(st)

    def declare_structvar(self, n):
        sd = self.structdefs[n.tname]
        nm = n.name
        if nm in COLORS or nm in KEYWORDS or nm in TYPE_NAMES or nm in self.structdefs:
            self.err(n, "'%s' ayrilmis bir kelime, degisken adi olamaz" % nm)
        if nm in self.syms or nm in self.structvars or nm in self.funcs or nm in self.sounds:
            self.err(n, "'%s' zaten tanimli" % nm)
        cname = self.mkc(nm)
        self.structvars[nm] = (n.tname, cname)
        for ft, fn, fdims, fline in sd.fields:
            s = Sym(nm + '::' + fn, ft, fdims, cname + '.m_' + fn, n.line)
            s.is_param = False
            s.is_member = True
            self.syms[s.name] = s

    def struct_typedefs(self):
        L = []
        for sn, sd in self.structdefs.items():
            if not any(t == sn for t, _c in self.structvars.values()):
                continue
            L.append('typedef %s {' % ('struct' if sd.skind == 'class' else 'union'))
            for ft, fn, fdims, fline in sd.fields:
                ct = TYPEINFO[ft][2]
                if ft == 'chr' and len(fdims) == 1:
                    dims = '[%d]' % (fdims[0] + 1)
                else:
                    dims = ''.join('[%d]' % d for d in fdims)
                L.append('    %s m_%s%s;' % (ct, fn, dims))
            L.append('} sgs_t_%s;   /* %s %s */' % (sn, sd.skind, sn))
        return L

    def sym(self, name, line):
        s = self.syms.get(name)
        if s is None:
            self.err(line, 'tanimsiz degisken: %s' % name)
        return s

    def handle(self, name):
        if name not in self.handles:
            self.handles[name] = 'sgs_f_' + name
        self.use('file')
        return self.handles[name]

    # ---------------------------------------------------------------- ana akis
    def compile(self):
        self.collect()
        self.find_app()
        for it in self.items:
            if it.kind == 'func':
                self.gen_func(it)

        main_buf = []
        self.buf = main_buf
        self.ind = 1
        self.cur_func = None
        self.last_comment = 0
        for it in self.items:
            if it is self.app_node:
                if self.app_dynamic:
                    main_buf.extend(self.prologue())
                    main_buf.append('')
                continue
            if it.kind in ('func', 'decl', 'sound', 'structdef'):
                continue
            self.stmt(it)
        self.check_recursion()
        return self.assemble(main_buf)

    def find_app(self):
        seen_exec = False
        pre = []
        for it in self.items:
            if it.kind == 'callstmt' and it.call.name == 'app':
                if self.app_node is not None:
                    self.err(it, 'app(...) yalnizca bir kez yazilabilir')
                if seen_exec:
                    self.err(it, 'app(...) programin ilk calistirilan satiri olmali '
                                 '(baska komutlardan once)')
                if it.line >= FILE_LINE:
                    self.err(it, 'INCLUDE edilen dosyada app(...) olamaz (yalnizca ana programda)')
                self.app_node = it
                self.parse_app(it)
                if pre and not self.app_dynamic:
                    self.err(pre[0], 'app(...) programin ilk calistirilan satiri olmali '
                                     '(PUTS gibi komutlar ancak app() degisken kullaniyorsa '
                                     'ondan once gelebilir: app(#s baslik, #s renk))')
                self.app_pre = pre
            elif (it.kind in ('puts', 'arith', 'bitnot', 'incr', 'square') and
                  self.app_node is None and it.line < FILE_LINE):
                pre.append(it)
            elif it.kind not in ('func', 'decl', 'sound', 'structdef'):
                if it.line >= FILE_LINE:
                    self.err(it, 'INCLUDE edilen dosyada calistirilan komut olamaz; yalnizca '
                                 'degisken, fonksiyon, Sound, class/common tanimlari')
                seen_exec = True

    def parse_app(self, it):
        """app(); app("B"); app("B", RENK); app("B", RENK, LEFT|RIGHT);
           app(#s baslik, #s renk_adi | #i renk_kodu, LEFT|RIGHT)"""
        args = it.call.args
        if len(args) == 0:
            self.app_mode = 'blank'
            return
        if len(args) > 3:
            self.err(it, 'app("Baslik", RENK, LEFT/RIGHT) en cok 3 parametre alir')

        def is_win(a):
            return a.mark is None and a.expr.kind == 'var' and a.expr.name in ('LEFT', 'RIGHT')
        rest = list(args)
        win = None
        if len(rest) == 3:
            if not is_win(rest[2]):
                self.err(it, 'app("Baslik", RENK, LEFT) / RIGHT: ucuncu parametre LEFT ya da RIGHT '
                             'olmali (pencere parametresi degisken olamaz)')
            win = rest.pop().expr.name
        elif len(rest) == 2 and is_win(rest[1]) and rest[1].expr.name not in self.syms:
            win = rest.pop().expr.name
        self.app_mode = 'banner'
        if win is not None:
            self.app_win = 0 if win == 'LEFT' else 1

        t = rest[0]
        te = t.expr
        if te.kind == 'str' and t.mark in (None, 's'):
            self.app_title = te.val
        elif te.kind == 'var' and t.mark in (None, 's') and self.sym(te.name, te.line).is_chr_array:
            self.app_title_var = self.sym(te.name, te.line)
            self.app_dynamic = True
            self.use('bantitle')
        else:
            self.err(it, 'app(...) baslik: metin ("Baslik") ya da #s chr dizisi olmali')

        if len(rest) == 2:
            c = rest[1]
            ce = c.expr
            if ce.kind == 'num' and c.mark in (None, 'i'):
                if ce.value > 255:
                    self.err(it, 'app("Baslik", RENK): RENK bir renk adi (ornek GREEN) '
                                 'ya da 0-255 arasi sabit sayi olmali')
                self.app_color = ce.value
            elif ce.kind == 'var' and c.mark in (None, 's') and self.sym(ce.name, ce.line).is_chr_array:
                self.app_color_kind = 'str'
                self.app_color_sym = self.sym(ce.name, ce.line)
                self.app_dynamic = True
                self.use('colname')
            elif c.mark == 's':
                self.err(it, 'app(..., #s renk): #s bir chr dizisi (renk adi metni) olmali')
            else:
                self.app_color_kind = 'num'
                self.app_color_code = unparen(self.ex_num(ce)[0])
                self.app_dynamic = True

    def gen_func(self, f):
        fn = self.funcs[f.name]
        self.cur_func = f.name
        self.calls.setdefault(f.name, set())
        self.buf = []
        self.ind = 1
        self.last_comment = 0
        sigp = []
        for tn, s in fn.params:
            sigp.append('%s %s_p' % (TYPEINFO[tn][2], s.cname))
            self.emit('%s = %s_p;' % (s.cname, s.cname))
        for st in f.body:
            self.stmt(st)
        ret = 'void' if f.ret == 'U0' else TYPEINFO[f.ret][2]
        if f.ret != 'U0':
            self.emit('return 0;')
        sig = 'static %s %s(%s)' % (ret, fn.cname, ', '.join(sigp) if sigp else 'void')
        self.protos.append(sig + ';')
        self.func_text.append(sig + ' {\n' + '\n'.join(self.buf) + '\n}\n')
        self.cur_func = None

    def check_recursion(self):
        state = {}

        def dfs(fn, path):
            state[fn] = 1
            for callee in sorted(self.calls.get(fn, ())):
                if state.get(callee) == 1:
                    raise SgsError('ozyineleme (recursion) desteklenmiyor: %s' %
                                   ' -> '.join(path + [fn, callee]), self.funcs_line(callee))
                if callee not in state:
                    dfs(callee, path + [fn])
            state[fn] = 2

        for fn in list(self.calls.keys()):
            if fn not in state:
                dfs(fn, [])

    def funcs_line(self, name):
        for it in self.items:
            if it.kind == 'func' and it.name == name:
                return it.line
        return 0

    # ---------------------------------------------------------------- deyimler
    def stmt(self, n):
        if n is None or n.kind in ('decl', 'sound', 'structdef'):
            return
        self.src_comment(n.line)
        getattr(self, 'st_' + n.kind)(n)

    def simple(self, n):
        getattr(self, 'st_' + n.kind)(n)

    def block(self, stmts):
        self.ind += 1
        for s in stmts:
            self.stmt(s)
        self.ind -= 1

    def cond(self, n):
        code, ty = self.ex_val(n)
        if ty == 'fl':
            return '((%s) & 0x7FFFFFFFU) != 0' % unparen(code)
        return unparen(code)

    def st_if(self, n):
        first = True
        for c, blk in n.conds:
            self.emit(('if (%s) {' if first else '} else if (%s) {') % self.cond(c))
            first = False
            self.block(blk)
        if n.els is not None:
            self.emit('} else {')
            self.block(n.els)
        self.emit('}')

    def st_while(self, n):
        self.emit('while (%s) {' % self.cond(n.cond))
        self.block(n.body)
        self.ind += 1
        self.emit('SGS_YIELD();')
        self.ind -= 1
        self.emit('}')

    def st_until(self, n):
        self.emit('while (!(%s)) {' % self.cond(n.cond))
        self.block(n.body)
        self.ind += 1
        self.emit('SGS_YIELD();')
        self.ind -= 1
        self.emit('}')

    def st_for(self, n):
        self.simple(n.init)
        self.emit('while (%s) {' % self.cond(n.cond))
        self.block(n.body)
        self.ind += 1
        self.emit('SGS_YIELD();')
        self.simple(n.step)
        self.ind -= 1
        self.emit('}')

    def st_return(self, n):
        if self.cur_func is None:
            self.err(n, 'return yalnizca fonksiyon icinde kullanilabilir')
        if n.value is None:
            self.emit('return;' if self.funcs[self.cur_func].ret == 'U0' else 'return 0;')
        else:
            if self.funcs[self.cur_func].ret == 'U0':
                self.err(n, 'U0 fonksiyon deger donduremez')
            if self.funcs[self.cur_func].ret == 'FL':
                self.emit('return %s;' % self.ex_fl(n.value))
            else:
                code, ty = self.ex_num(n.value)
                self.emit('return %s;' % unparen(code))

    def st_goto(self, n):
        if n.mode == 'st00':
            self.use('quit')
            self.emit('sgs_quit();')
        else:
            self.emit('for (;;) SGS_YIELD();')

    def st_callstmt(self, n):
        c = n.call
        if c.name == 'app':
            self.err(n, 'app(...) programin ilk satiri olmali')
        if c.name in self.funcs:
            self.emit(self.user_call(c) + ';')
            return
        r = self.builtin(c, 'stmt')
        if r[0] == 'stmt':
            for ln in r[1]:
                self.emit(ln)
        else:
            self.emit('(void)%s;' % r[1])

    # --- PUTS ---
    def st_puts(self, n):
        t = n.target
        v = n.value
        if t.kind == 'ptrset':
            s = self.sym(t.name, t.line)
            if s.is_array:
                self.err(t, 'isaretci bir dizi olamaz')
            code, ty = self.ex_num(v)
            self.emit('%s = %s;' % (s.cname, unparen(code)))
            return
        if t.kind == 'deref':
            lv, lty, _ = self.lvalue(t)
            self.emit('%s = %s;' % (lv, self.value_for(lty, v)))
            return
        s = self.sym(t.name, t.line)
        if t.kind == 'var' and s.is_array:
            if s.is_chr_array:
                self.assign_chr_array(s, v, t)
            else:
                if v.kind != 'arrlit':
                    self.err(t, "'%s' bir dizi; deger olarak {..} listesi verin" % s.name)
                self.assign_arrlit(s, v)
            return
        if v.kind == 'arrlit':
            self.err(t, "'%s' dizi degil; {..} listesi atanamaz" % s.name)
        lv, lty, _ = self.lvalue(t)
        self.emit('%s = %s;' % (lv, self.value_for(lty, v)))

    def value_for(self, lty, v):
        """atanan degeri hedef tipine gore C koduna cevir (hedef FL ise ondalikli)"""
        if lty != 'fl':
            code, ty = self.ex_num(v)
            return unparen(code)
        if v.kind == 'call' and v.name not in self.funcs:
            a = v.args
            if v.name == 'val' and len(a) == 1:           # PUTS fl, val(yazi): ondalikli oku
                self.use('flt_parse')
                return 'sgs_fval(%s)' % self.str_src(a[0].expr)
            if v.name == 'readv' and len(a) <= 1 and not (a and a[0].expr.kind == 'handle'):
                self.use('readv_f')
                return 'sgs_readv_f(%s)' % (self.str_src(a[0].expr) if a else '0')
            if v.name == 'readv' and len(a) == 1:
                self.use('file_readf')
                return 'sgs_freadf(&%s)' % self.handle(a[0].expr.name)
        return unparen(self.ex_fl(v))

    def assign_arrlit(self, s, lit):
        c = s.cname
        self.use('zero')
        self.emit('sgs_zero(%s, sizeof(%s));' % (c, c))

        def rec(node, depth, prefix):
            if len(node.items) > s.dims[depth]:
                self.err(node, 'liste dizi boyutundan uzun (%d > %d)' % (len(node.items), s.dims[depth]))
            for i, it in enumerate(node.items):
                pre = prefix + '[%d]' % i
                if depth < len(s.dims) - 1:
                    if it.kind != 'arrlit':
                        self.err(it, 'cok boyutlu dizide ic ice {..} listeleri gerekli')
                    rec(it, depth + 1, pre)
                else:
                    if it.kind == 'arrlit':
                        self.err(it, 'liste cok derin')
                    self.emit('%s%s = %s;' % (c, pre, self.value_for(s.ty(), it)))
        rec(lit, 0, '')

    def assign_chr_array(self, s, v, t):
        N = s.dims[0]
        dst = s.cname
        if v.kind == 'str':
            if len(v.val) > N:
                self.err(t, "metin (%d karakter) '%s' dizisine sigmiyor (boyut %d)" % (len(v.val), s.name, N))
            self.use('scopy')
            self.emit('sgs_scopy(%s, %d, %s);' % (dst, N, c_string(v.val)))
            return
        if v.kind == 'var':
            src = self.sym(v.name, v.line)
            if not src.is_chr_array:
                self.err(v, "'%s' chr dizisi degil" % v.name)
            self.use('scopy')
            self.emit('sgs_scopy(%s, %d, %s);' % (dst, N, src.cname))
            return
        if v.kind == 'call':
            self.str_func(dst, N, v)
            return
        self.err(t, "chr dizisine metin, chr dizisi ya da metin donduren bir islev atanabilir")

    def str_func(self, dst, N, c):
        nm = c.name
        a = c.args
        if nm == 'readv':
            if len(a) == 0:
                self.use('readv')
                self.emit('sgs_readv(%s, %d, 0);' % (dst, N))
            elif a[0].expr.kind == 'handle':
                self.emit('sgs_freadline(&%s, %s, %d);' % (self.handle(a[0].expr.name), dst, N))
            else:
                self.use('readv')
                self.emit('sgs_readv(%s, %d, %s);' % (dst, N, self.str_src(a[0].expr)))
            return
        if nm == 'up_str':
            self.argc(c, 1, 1)
            self.use('strfn')
            self.emit('sgs_up_str(%s, %d, %s);' % (dst, N, self.str_src(a[0].expr)))
        elif nm == 'str':
            self.argc(c, 1, 1)
            self.use('strfn')
            self.emit('sgs_str_letters(%s, %d, %s);' % (dst, N, self.str_src(a[0].expr)))
        elif nm == 'getchar':
            self.argc(c, 2, 3)
            self.use('strfn')
            start = unparen(self.ex_num(a[1].expr)[0])
            cnt = unparen(self.ex_num(a[2].expr)[0]) if len(a) == 3 else '-1'
            self.emit('sgs_getchar(%s, %d, %s, %s, %s);' % (dst, N, self.str_src(a[0].expr), start, cnt))
        elif nm == 'type_str':
            self.argc(c, 1, 1)
            if a[0].mark in ('x', 'b'):
                code, ty = self.bit_operand(a[0].expr, '#' + a[0].mark)
                self.use('type_str_x')
                self.emit('sgs_type_str_%s(%s, %d, (uint64_t)(uint%d_t)(%s));'
                          % (a[0].mark, dst, N, ty[0], unparen(code)))
                return
            if a[0].mark == 'f':
                code, ty = self.ex_fl(a[0].expr), 'fl'
            else:
                code, ty = self.ex_val(a[0].expr)
            if ty == 'fl':
                self.use('type_str_f')
                self.emit('sgs_type_str_f(%s, %d, %s);' % (dst, N, unparen(code)))
            else:
                self.use('type_str')
                self.emit('sgs_type_str_%s(%s, %d, %s);' % ('i' if ty[1] else 'u', dst, N, unparen(code)))
        elif nm in ('left_str', 'right_str'):
            self.argc(c, 2, 2)
            self.use('strfn')
            cnt = unparen(self.ex_num(a[1].expr)[0])
            self.emit('sgs_%s(%s, %d, %s, %s);' % (nm, dst, N, self.str_src(a[0].expr), cnt))
        elif nm == 'FileSize':
            self.argc(c, 1, 2)
            self.use('fsize_str')
            drive = '0'
            if len(a) == 2:
                d = a[1].expr
                if d.kind == 'num':
                    if d.value not in (1, 2):
                        self.err(c, 'disk numarasi 1 (birincil) ya da 2 (ikincil) olmali')
                    drive = str(d.value - 1)
                else:
                    drive = sub1(self.na(c, 1))
            self.emit('sgs_filesize_str(%s, %d, %s, %s);' % (dst, N, drive, self.name_src(a[0].expr)))
        elif nm == 'add_str':
            self.argc(c, 3, 3)
            self.use('add_str')
            d = a[2].expr
            if d.kind != 'var' or d.name not in ('left', 'right'):
                self.err(c, 'add_str\'in 3. parametresi left ya da right olmali')
            self.emit('sgs_add_str(%s, %d, %s, %s, %d);' % (
                dst, N, self.str_src(a[0].expr), self.str_src(a[1].expr),
                1 if d.name == 'right' else 0))
        else:
            self.err(c, "'%s' metin donduren bir islev degil" % nm)

    # --- ADD SUB MUL DIV, +++ , ** , flush ---
    def bit_operand(self, e, what):
        code, ty = self.ex_val(e)
        if ty == 'fl':
            self.err(e, '%s FL (ondalikli) ile kullanilamaz; once tamsayiya atayin' % what)
        return code, ty

    def st_bitnot(self, n):
        lv, lty, _ = self.lvalue(n.target)
        if lty == 'fl':
            self.err(n, 'NOT FL (ondalikli) ile kullanilamaz')
        self.emit('%s = ~%s;' % (lv, lv))

    def st_arith(self, n):
        lv, lty, _ = self.lvalue(n.target)
        if n.op in ('AND', 'OR', 'XOR'):
            if lty == 'fl':
                self.err(n, '%s FL (ondalikli) ile kullanilamaz' % n.op)
            code, vty = self.bit_operand(n.value, n.op)
            self.emit('%s %s %s;' % (lv, {'AND': '&=', 'OR': '|=', 'XOR': '^='}[n.op], unparen(code)))
            return
        if lty == 'fl':
            fn = {'ADD': 'fadd', 'SUB': 'fsub', 'MUL': 'fmul', 'DIV': 'fdiv'}[n.op]
            self.emit('%s = sgs_%s(%s, %s);' % (lv, fn, lv, unparen(self.ex_fl(n.value))))
            return
        code, vty = self.ex_num(n.value)
        code = unparen(code)
        if n.op == 'ADD':
            self.emit('%s += %s;' % (lv, code))
        elif n.op == 'SUB':
            self.emit('%s -= %s;' % (lv, code))
        elif n.op == 'MUL':
            self.emit('%s *= %s;' % (lv, code))
        else:
            ct = common(lty, vty)
            self.emit('%s = %s;' % (lv, self.div_code(lv, code, ct)))

    def st_incr(self, n):
        lv, lty, _ = self.lvalue(n.target)
        if lty == 'fl':
            self.use('flt')
            self.emit('%s = sgs_fadd(%s, SGS_F_ONE);' % (lv, lv))
            return
        self.emit('%s++;' % lv)

    def st_square(self, n):
        lv, lty, _ = self.lvalue(n.target)
        if lty == 'fl':
            self.use('flt')
            self.emit('%s = sgs_fmul(%s, %s);' % (lv, lv, lv))
            return
        self.emit('%s *= %s;' % (lv, lv))

    def st_flush(self, n):
        t = n.target
        if t.kind == 'var':
            s = self.sym(t.name, t.line)
            if s.is_array:
                self.use('zero')
                self.emit('sgs_zero(%s, sizeof(%s));' % (s.cname, s.cname))
                return
        lv, lty, _ = self.lvalue(t)
        self.emit('%s = 0;' % lv)

    def div_code(self, a, b, ty):
        name = {(32, False): 'divu32', (32, True): 'divi32',
                (64, False): 'divu64', (64, True): 'divi64'}[ty]
        self.use('div64' if ty[0] == 64 else 'div32')
        return 'sgs_%s(%s, %s)' % (name, a, b)

    # ---------------------------------------------------------------- degerler
    def idx_expr(self, e):
        if e.kind == 'num':
            if e.value < 1:
                self.err(e, 'dizi indeksleri 1\'den baslar')
            return str(e.value - 1)
        code, ty = self.ex_num(e)
        return sub1(unparen(code))

    def index_code(self, n):
        s = self.sym(n.name, n.line)
        if not s.is_array:
            self.err(n, "'%s' dizi degil" % n.name)
        if len(n.idx) != len(s.dims):
            self.err(n, "'%s' icin %d indeks gerekli" % (n.name, len(s.dims)))
        parts = []
        for k, e in enumerate(n.idx):
            if e.kind == 'num' and e.value > s.dims[k]:
                self.err(e, "indeks %d, '%s' boyutunu (%d) asiyor" % (e.value, n.name, s.dims[k]))
            parts.append('[%s]' % self.idx_expr(e))
        return s.cname + ''.join(parts), s.ty(), s

    def lvalue(self, n):
        if n.kind == 'var':
            s = self.sym(n.name, n.line)
            if s.is_array:
                self.err(n, "'%s' bir dizi; indeks verin ya da PUTS/flush ile tum diziyi kullanin" % n.name)
            return s.cname, s.ty(), s
        if n.kind == 'index':
            return self.index_code(n)
        if n.kind == 'deref':
            s = self.sym(n.name, n.line)
            info = TYPEINFO[n.tname]
            return '(*(volatile %s *)(uintptr_t)%s)' % (info[2], s.cname), tname_ty(n.tname), s
        self.err(n, 'bu bir hedef degil')

    def ex_num(self, n):
        """tamsayi ifadesi (ondalikli ise sifira dogru kirpilarak tamsayiya cevrilir)"""
        code, ty = self.ex_val(n)
        if ty == 'fl':
            if n.kind == 'fnum':
                v = int(f32_val(n.bits))
                return self.ex(Node('num', n.line, value=v, raw=str(v)))
            self.use('flt')
            return 'sgs_f2i(%s)' % unparen(code), (64, True)
        return code, ty

    def ex_fl(self, n):
        """ondalikli (FL) ifade: tamsayi ise ondalikliya cevrilir"""
        if n.kind == 'num':
            return '0x%08XU' % f32_bits(float(n.value))
        code, ty = self.ex_val(n)
        return self.to_fl(code, ty)

    def to_fl(self, code, ty):
        if ty == 'fl':
            return code
        self.use('flt')
        if ty[1]:
            return 'sgs_i2f((int64_t)%s)' % code
        return 'sgs_u2f((uint64_t)%s)' % code

    def ex_val(self, n):
        code, ty = self.ex(n)
        if ty == 'str':
            if n.kind == 'str' and len(n.val) == 1:
                return c_char(n.val[0]), (8, False)
            if n.kind == 'var':
                self.err(n, "'%s' bir metin; sayi bekleniyordu (metin karsilastirmasi icin vcmp kullanin)" % n.name)
            self.err(n, 'sayi bekleniyordu, metin bulundu (tek karakterlik "x" kullanabilirsiniz)')
        if ty == 'handle':
            self.err(n, 'dosya (@..) burada kullanilamaz')
        return code, ty

    def ex(self, n):
        k = n.kind
        if k == 'num':
            ty = num_type(n.value)
            raw = n.raw
            if ty == (64, False):
                raw += 'ULL'
            elif ty == (32, False):
                raw += 'U'
            return raw, ty
        if k == 'fnum':
            self.use('flt')
            return '0x%08XU' % n.bits, 'fl'
        if k == 'str':
            return c_string(n.val), 'str'
        if k == 'var':
            s = self.sym(n.name, n.line)
            if s.is_array:
                if s.is_chr_array:
                    return s.cname, 'str'
                self.err(n, "'%s' bir dizi; indeks gerekli" % n.name)
            return s.cname, s.ty()
        if k == 'index':
            code, ty, s = self.index_code(n)
            return code, ty
        if k == 'deref':
            code, ty, s = self.lvalue(n)
            return code, ty
        if k == 'call':
            return self.call_expr(n)
        if k == 'un':
            if n.op == '&':
                e = n.e
                if e.kind == 'var':
                    s = self.sym(e.name, e.line)
                    if s.is_array:
                        return '((uint32_t)(uintptr_t)&%s[0])' % s.cname, (32, False)
                    return '((uint32_t)(uintptr_t)&%s)' % s.cname, (32, False)
                if e.kind == 'index':
                    code, ty, s = self.index_code(e)
                    return '((uint32_t)(uintptr_t)&%s)' % code, (32, False)
                self.err(n, "& yalnizca degisken/dizi elemani icin kullanilir")
            code, ty = self.ex_val(n.e)
            if ty == 'fl':
                self.use('flt')
                if n.op == '!':
                    return '(((%s) & 0x7FFFFFFFU) == 0)' % unparen(code), (32, True)
                return '((%s) ^ 0x80000000U)' % unparen(code), 'fl'
            if n.op == '!':
                return '(!%s)' % code, (32, True)
            return '(-%s)' % code, promote(ty) if not ty[1] and ty[0] < 32 else ty
        if k == 'bin':
            lc, lt = self.ex_val(n.l)
            rc, rt = self.ex_val(n.r)
            if lt == 'fl' or rt == 'fl':
                a, b = self.to_fl(lc, lt), self.to_fl(rc, rt)
                self.use('flt')
                if n.op in ('==', '!=', '<', '>', '<=', '>='):
                    fn = {'==': 'feq', '!=': 'fne', '<': 'flt', '>': 'fgt', '<=': 'fle', '>=': 'fge'}[n.op]
                    return 'sgs_%s(%s, %s)' % (fn, a, b), (32, True)
                fn = {'+': 'fadd', '-': 'fsub', '*': 'fmul', '/': 'fdiv'}[n.op]
                return 'sgs_%s(%s, %s)' % (fn, a, b), 'fl'
            if n.op in ('==', '!=', '<', '>', '<=', '>='):
                return '(%s %s %s)' % (lc, n.op, rc), (32, True)
            ct = common(lt, rt)
            if n.op == '/':
                return self.div_code(unparen(lc), unparen(rc), ct), ct
            return '(%s %s %s)' % (lc, n.op, rc), ct
        if k == 'handle':
            return None, 'handle'
        if k == 'arrlit':
            self.err(n, '{..} listesi burada kullanilamaz')
        self.err(n, 'gecersiz ifade')

    def str_src(self, n):
        if n.kind == 'str':
            return c_string(n.val)
        if n.kind == 'var':
            s = self.sym(n.name, n.line)
            if s.is_chr_array:
                return s.cname
        self.err(n, 'burada metin ("..." ya da chr dizisi) bekleniyordu')

    def argc(self, c, lo, hi):
        n = len(c.args)
        if n < lo or n > hi:
            if lo == hi:
                self.err(c, "%s(...) %d parametre ister, %d verildi" % (c.name, lo, n))
            self.err(c, "%s(...) %d-%d parametre ister, %d verildi" % (c.name, lo, hi, n))

    def na(self, c, i):
        """i. parametreyi sayi olarak C koduna cevir"""
        code, ty = self.ex_num(c.args[i].expr)
        return unparen(code)

    # ---------------------------------------------------------------- cagrilar
    def user_call(self, c):
        fn = self.funcs[c.name]
        if len(c.args) != len(fn.params):
            self.err(c, "%s(...) %d parametre ister, %d verildi" % (c.name, len(fn.params), len(c.args)))
        if self.cur_func is not None:
            self.calls.setdefault(self.cur_func, set()).add(c.name)
        parts = []
        for a, (ptn, _ps) in zip(c.args, fn.params):
            if ptn == 'FL':
                parts.append(unparen(self.ex_fl(a.expr)))
            else:
                code, ty = self.ex_num(a.expr)
                parts.append(unparen(code))
        return '%s(%s)' % (fn.cname, ', '.join(parts))

    def call_expr(self, c):
        if c.name in self.funcs:
            if self.funcs[c.name].ret == 'U0':
                self.err(c, "%s() U0 (deger donmez); ifade icinde kullanilamaz" % c.name)
            return self.user_call(c), tname_ty(self.funcs[c.name].ret)
        if c.name in STR_FUNCS:
            self.err(c, "%s() metin uretir; sadece 'PUTS chr_dizisi, %s(...);' seklinde kullanilabilir"
                     % (c.name, c.name))
        r = self.builtin(c, 'expr')
        if r[0] == 'stmt':
            self.err(c, "%s() deger dondurmez, ifade icinde kullanilamaz" % c.name)
        return r[1], r[2]

    def builtin(self, c, ctx):
        h = getattr(self, 'b_' + c.name, None)
        if h is None:
            self.err(c, 'tanimsiz komut/fonksiyon: %s' % c.name)
        return h(c, ctx)

    # yardimcilar: sonuc turleri
    @staticmethod
    def S(lines):
        return ('stmt', lines)

    @staticmethod
    def X(code, ty):
        return ('expr', code, ty)

    def stmt_call(self, c, cfunc, n):
        self.argc(c, n, n)
        return self.S(['%s(%s);' % (cfunc, ', '.join(self.na(c, i) for i in range(n)))])

    def expr_call(self, c, cfunc, n, ty):
        self.argc(c, n, n)
        return self.X('%s(%s)' % (cfunc, ', '.join(self.na(c, i) for i in range(n))), ty)

    # ---- yazi ve ekran ----
    def fmt_items(self, args, c):
        items = []
        for a in args:
            e = a.expr
            if e.kind == 'handle':
                self.err(c, 'dosya (@..) burada kullanilamaz')
            if a.mark == 'f':
                self.use('flt')
                items.append(('f', self.ex_fl(e)))
                continue
            if a.mark in ('x', 'b'):
                code, ty = self.bit_operand(e, '#' + a.mark)
                items.append((a.mark, '(uint64_t)(uint%d_t)(%s)' % (ty[0], unparen(code))))
                continue
            want_text = (a.mark == 's')
            want_int = (a.mark == 'i')
            if not want_int:
                if e.kind == 'str':
                    items.append(('lit', c_string(e.val)))
                    continue
                if e.kind == 'var':
                    s = self.sym(e.name, e.line)
                    if s.is_chr_array:
                        items.append(('str', s.cname))
                        continue
                if want_text:
                    if e.kind in ('var', 'index'):
                        code, ty = self.ex(e)
                        s = self.syms.get(e.name)
                        if s is not None and s.is_chr:
                            items.append(('chr', code))
                            continue
                    self.err(e, '#s icin metin ya da chr degiskeni gerekli')
            code, ty = self.ex_num(e) if want_int else self.ex_val(e)
            code = unparen(code)
            if ty == 'fl':
                items.append(('f', code))
                continue
            items.append(('i' if ty[1] else 'u', code))
        return items

    def b_msgv(self, c, ctx):
        if not c.args:
            self.err(c, 'msgv(...) en az bir parametre ister')
        lines = []
        for kind, code in self.fmt_items(c.args, c):
            if kind in ('lit', 'str'):
                lines.append('sys_write(%s);' % code)
            elif kind == 'chr':
                lines.append('sys_putc(%s);' % code)
            elif kind == 'f':
                self.use('flt_print')
                lines.append('sgs_put_f(%s);' % code)
            elif kind in ('x', 'b'):
                self.use('put_hex')
                lines.append('sgs_put_%s(%s);' % (kind, code))
            else:
                self.use('put_num')
                lines.append('sgs_put_%s(%s);' % (kind, code))
        return self.S(lines)

    def b_fmsg(self, c, ctx):
        if len(c.args) < 2 or c.args[0].expr.kind != 'handle':
            self.err(c, 'fmsg(@dosya, ...) biciminde yazin')
        h = self.handle(c.args[0].expr.name)
        lines = []
        for kind, code in self.fmt_items(c.args[1:], c):
            if kind in ('lit', 'str'):
                lines.append('sgs_fputs(&%s, %s);' % (h, code))
            elif kind == 'chr':
                lines.append('sgs_fputc(&%s, %s);' % (h, code))
            elif kind == 'f':
                self.use('file_putf')
                lines.append('sgs_fputf(&%s, %s);' % (h, code))
            elif kind in ('x', 'b'):
                self.use('file_puthex')
                lines.append('sgs_fput%s(&%s, %s);' % (kind, h, code))
            else:
                self.use('file_putnum')
                lines.append('sgs_fput%s(&%s, %s);' % (kind, h, code))
        return self.S(lines)

    def b_color(self, c, ctx):
        self.argc(c, 2, 2)
        self.use('color')
        return self.S(['sgs_color(%s, %s);' % (self.na(c, 0), self.na(c, 1))])

    def b_at(self, c, ctx):
        return self.stmt_call(c, 'sys_con_setcursor', 2)

    def b_clear(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('clear')
        return self.S(['sgs_clear();'])

    def b_rect(self, c, ctx):
        return self.stmt_call(c, 'sys_fb_fillrect', 5)

    def b_square(self, c, ctx):
        self.argc(c, 4, 4)
        self.use('square')
        return self.S(['sgs_square(%s);' % ', '.join(self.na(c, i) for i in range(4))])

    def b_pixel(self, c, ctx):
        return self.stmt_call(c, 'sys_fb_putpixel', 3)

    def b_line(self, c, ctx):
        self.argc(c, 5, 5)
        self.use('line')
        return self.S(['sgs_line(%s);' % ', '.join(self.na(c, i) for i in range(5))])

    def b_fill(self, c, ctx):
        self.argc(c, 1, 1)
        self.use('screen')
        return self.S(['sgs_fill(%s);' % self.na(c, 0)])

    def b_screen_w(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('screen')
        return self.X('sgs_screen_w()', (32, False))

    def b_screen_h(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('screen')
        return self.X('sgs_screen_h()', (32, False))

    def b_get_pixel(self, c, ctx):
        return self.expr_call(c, 'sys_fb_getpixel', 2, (32, False))

    def b_hud_hide(self, c, ctx):
        self.argc(c, 0, 0)
        return self.S(['sys_hud_hide();'])

    def b_hud_show(self, c, ctx):
        self.argc(c, 0, 0)
        return self.S(['sys_hud_show();'])

    # ---- klavye / fare ----
    def b_key_hit(self, c, ctx):
        return self.expr_call(c, 'sgs_kbhit', 0, (32, True))

    def b_key_get(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('key')
        return self.X('sgs_key_get()', (8, False))

    def b_key_wait(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('keywait')
        return self.X('sgs_key_wait()', (8, False))

    def b_mouse_x(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('mouse')
        return self.X('sgs_mouse_x()', (32, True))

    def b_mouse_y(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('mouse')
        return self.X('sgs_mouse_y()', (32, True))

    def b_mouse_left(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('mouse')
        return self.X('sgs_mouse_btn(TKOS_MOUSE_BTN_LEFT)', (32, True))

    def b_mouse_right(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('mouse')
        return self.X('sgs_mouse_btn(TKOS_MOUSE_BTN_RIGHT)', (32, True))

    def b_mouse_middle(self, c, ctx):
        self.argc(c, 0, 0)
        self.use('mouse')
        return self.X('sgs_mouse_btn(TKOS_MOUSE_BTN_MIDDLE)', (32, True))

    def b_readv(self, c, ctx):
        """readv() sayi baglaminda (PUTS sayi, readv();). chr dizisine atama str_func'ta."""
        a = c.args
        if len(a) == 0:
            self.use('readv_num')
            return self.X('sgs_readv_num(0)', (64, False))
        if a[0].expr.kind == 'handle':
            self.use('file_readnum')
            return self.X('sgs_freadnum(&%s)' % self.handle(a[0].expr.name), (64, False))
        self.use('readv_num')
        return self.X('sgs_readv_num(%s)' % self.str_src(a[0].expr), (64, False))

    # ---- ses / zaman / rastgele ----
    def b_beep(self, c, ctx):
        self.uses_beep = True
        return self.stmt_call(c, 'sys_snd_freq', 1)

    def b_beep_off(self, c, ctx):
        self.argc(c, 0, 0)
        self.uses_beep = True
        return self.S(['sys_snd_stop();'])

    def b_sleep(self, c, ctx):
        self.argc(c, 1, 1)
        self.use('wait')
        return self.S(['sgs_wait_ms(%s);' % self.na(c, 0)])

    def b_uptime(self, c, ctx):
        return self.expr_call(c, 'sys_uptime_ms', 0, (32, False))

    def b_rand(self, c, ctx):
        self.argc(c, 0, 1)
        self.use('rand')
        return self.X('sgs_rand(%s)' % (self.na(c, 0) if c.args else '0'), (32, False))

    def _clock(self, c, what):
        self.argc(c, 0, 0)
        self.use('clock')
        return self.X('sgs_clock(SGS_%s)' % what, (32, False))

    def b_clock_hour(self, c, ctx):
        return self._clock(c, 'HOUR')

    def b_clock_min(self, c, ctx):
        return self._clock(c, 'MIN')

    def b_clock_sec(self, c, ctx):
        return self._clock(c, 'SEC')

    def b_clock_day(self, c, ctx):
        return self._clock(c, 'DAY')

    def b_clock_month(self, c, ctx):
        return self._clock(c, 'MONTH')

    def b_clock_year(self, c, ctx):
        return self._clock(c, 'YEAR')

    # ---- bellek / marquee ----
    def b_mem_alloc(self, c, ctx):
        self.argc(c, 1, 1)
        return self.X('((uint32_t)(uintptr_t)sys_alloc(%s))' % self.na(c, 0), (32, False))

    def b_mem_free(self, c, ctx):
        self.argc(c, 1, 1)
        return self.S(['sys_free((void *)(uintptr_t)%s);' % self.na(c, 0)])

    def b_marquee(self, c, ctx):
        self.argc(c, 8, 8)
        text = self.str_src(c.args[4].expr)
        return self.X('sys_marquee_create((int)%s, (int)%s, (int)%s, (int)%s, %s, '
                      '(unsigned char)%s, (unsigned char)%s, (int)%s)' % (
                          self.na(c, 0), self.na(c, 1), self.na(c, 2), self.na(c, 3), text,
                          self.na(c, 5), self.na(c, 6), self.na(c, 7)), (32, True))

    def b_marquee_off(self, c, ctx):
        return self.stmt_call(c, 'sys_marquee_destroy', 1)

    # ---- metin sorgulari ----
    def b_vlen(self, c, ctx):
        self.argc(c, 1, 1)
        self.use('slen')
        return self.X('sgs_slen(%s)' % self.str_src(c.args[0].expr), (32, False))

    def b_vcmp(self, c, ctx):
        self.argc(c, 2, 2)
        self.use('scmp')
        return self.X('sgs_scmp(%s, %s)' % (self.str_src(c.args[0].expr),
                                            self.str_src(c.args[1].expr)), (32, True))

    def b_num(self, c, ctx):
        self.argc(c, 1, 1)
        self.use('val')
        return self.X('sgs_num(%s)' % self.str_src(c.args[0].expr), (64, False))

    def b_val(self, c, ctx):
        self.argc(c, 1, 1)
        self.use('val')
        return self.X('sgs_val(%s)' % self.str_src(c.args[0].expr), (64, False))

    def _bitop(self, c, op):
        self.argc(c, 2, 2)
        lc, lt = self.bit_operand(c.args[0].expr, c.name)
        rc, rt = self.bit_operand(c.args[1].expr, c.name)
        return self.X('(%s %s %s)' % (lc, op, rc), common(lt, rt))

    def b_AND(self, c, ctx):
        return self._bitop(c, '&')

    def b_OR(self, c, ctx):
        return self._bitop(c, '|')

    def b_XOR(self, c, ctx):
        return self._bitop(c, '^')

    def b_NOT(self, c, ctx):
        self.argc(c, 1, 1)
        code, ty = self.bit_operand(c.args[0].expr, 'NOT')
        return self.X('(~%s)' % code, promote(ty))

    def b_fval(self, c, ctx):
        """fval(yazi): bastaki ondalikli sayiyi (12.5, -0.25, 1e3) FL olarak oku"""
        self.argc(c, 1, 1)
        self.use('flt_parse')
        return self.X('sgs_fval(%s)' % self.str_src(c.args[0].expr), 'fl')

    def there_code(self, e):
        if e.kind == 'handle':
            return 'sgs_fexists(&%s)' % self.handle(e.name)
        if e.kind == 'str':
            return '1' if len(e.val) > 0 else '0'
        if e.kind == 'var':
            s = self.syms.get(e.name)
            if s is None:
                return '0'          # tanimsiz degisken -> yok
            if s.is_chr_array:
                return '(%s[0] != 0)' % s.cname
            if s.is_chr:
                return '(%s != 0)' % s.cname
            return '1'
        if e.kind == 'index':
            code, ty, s = self.index_code(e)
            return ('(%s != 0)' % code) if s.is_chr else '1'
        self.err(e, 'there(...) icin degisken ya da @dosya gerekli')

    def there_code_arg(self, a):
        """there(...) birinci parametresi: @dosya / degisken / FILE "ad" (birincil) / FILE2 "ad" (ikincil)"""
        if a.mark in ('file1', 'file2'):
            e = a.expr
            name = c_string(e.val) if e.kind == 'str' else self.str_src(e)
            return '(sys_fsize(%s, %s) >= 0)' % ('1' if a.mark == 'file2' else '0', name)
        return self.there_code(a.expr)

    def b_there(self, c, ctx):
        if len(c.args) == 1:
            code = self.there_code_arg(c.args[0])
            if ctx == 'expr':
                return self.X(code, (32, True))
            return self.S(['(void)%s;' % code])
        if len(c.args) == 2:
            if ctx == 'expr':
                self.err(c, 'there(x, #i sonuc) ifade icinde degil, tek basina yazilir')
            lv, lty, _ = self.lvalue(c.args[1].expr)
            return self.S(['%s = %s;' % (lv, self.there_code_arg(c.args[0]))])
        self.err(c, 'there(x) ya da there(x, #i sonuc) biciminde yazin')

    # ---- SysCmd("komut"): sistem kabuguna komut ----
    def b_SysCmd(self, c, ctx):
        self.argc(c, 1, 1)
        e = c.args[0].expr
        if e.kind == 'str':
            txt = e.val.decode('latin-1').strip()
            word = txt.split(' ')[0] if txt else ''
            if syscmd_class(txt) is None:
                self.err(c, "SysCmd(\"%s\"): '%s' desteklenmiyor. Arka plan: %s | Kabuk gorunur: %s | "
                            "Dogrudan: %s | Ozel: irig live (dogrudan), irig stop / ac97 vol N / ac97 tone (arka plan), "
                            "ac97 / irig status / irig test (kabuk), irig [sn] / wav_play / wav_play2 "
                            "(ses bitince doner)" % (txt, word, ' '.join(SYSCMD_BG), ' '.join(SYSCMD_FG),
                                              ' '.join(SYSCMD_EXEC)))
            if len(txt) > SYSCMD_MAXLEN:
                self.err(c, 'SysCmd komutu en fazla %d karakter olabilir' % SYSCMD_MAXLEN)
            if any(ch < 32 for ch in e.val):
                self.err(c, 'SysCmd komutunda kontrol karakteri (\\n gibi) olamaz')
        elif e.kind == 'var' and self.sym(e.name, e.line).is_chr_array:
            pass       # degiskenli komut: kontrol calisma zamaninda cekirdekte yapilir
        else:
            self.err(c, 'SysCmd(...) icin metin ("..") ya da chr dizisi gerekli')
        return self.X('sys_syscmd(%s)' % self.str_src(e), (32, True))

    # ---- WavBackPlay(DOSYA.WAV) / WavBackPlay_2(..) / WavStop(): arka planda wav ----
    # Kabuga ve SysCmd'ye girmeden dogrudan cekirdek wav gorevini baslatir; program
    # tus/fare/komut okumaya aynen devam eder. Program bitince ses KESILMEZ
    # (kabuktaki wav_play gibi); durdurmak icin WavStop() ya da kabukta ESC.
    def _wav_back(self, c, ctx, drive):
        self.argc(c, 1, 1)
        e = c.args[0].expr
        if e.kind != 'str' and not (e.kind == 'var' and self.sym(e.name, e.line).is_chr_array):
            self.err(c, '%s(...) icin dosya adi (KIIKII.WAV), metin ("..") ya da #s chr dizisi gerekli' % c.name)
        code = 'sys_wav_back_play(%d, %s)' % (drive, self.name_src(e))
        if ctx == 'expr':
            return self.X(code, (32, True))
        return self.S(['(void)%s;' % code])

    def b_WavBackPlay(self, c, ctx):
        return self._wav_back(c, ctx, 0)

    def b_WavBackPlay_2(self, c, ctx):
        return self._wav_back(c, ctx, 1)

    def b_WavStop(self, c, ctx):
        self.argc(c, 0, 0)
        return self.S(['sys_wav_stop();'])

    # ---- ses: Sounds(melodi) ----
    def b_Sounds(self, c, ctx):
        self.argc(c, 1, 1)
        e = c.args[0].expr
        if e.kind != 'var' or e.name not in self.sounds:
            self.err(c, 'Sounds(isim): isim, "Sound isim[] {..};" ile tanimlanmis olmali')
        cname = self.sounds[e.name][0]
        self.uses_beep = True
        self.use('sounds')
        return self.S(['sgs_sounds(%s, sizeof(%s) / sizeof(%s[0]));' % (cname, cname, cname)])

    # ---- butonlar / grafikler: adli nesneler ----
    def named_ref(self, a, c, table, find_fn, what, create=False):
        """Nesne adi: bos isim (Butonum), tirnakli ("Butonum") ya da chr dizisi (#s degisken).
        Donus: C ifadesi (sabit slot numarasi ya da calisma zamaninda ad aramasi)."""
        e = a.expr
        name = None
        if e.kind == 'str':
            name = e.val.decode('latin-1')
        elif e.kind == 'var':
            s = self.syms.get(e.name)
            if s is not None and s.is_chr_array:
                if create:
                    self.err(c, '%s adi sabit olmali (chr degiskeni olamaz)' % what)
                return '%s(%s)' % (find_fn, s.cname)
            if a.mark == 's' and s is not None:
                self.err(c, '#s icin chr dizisi gerekli')
            nm = e.name
            if nm in self.syms or nm in self.funcs or nm in self.sounds or nm in COLORS \
                    or nm in KEYWORDS or nm in TYPE_NAMES:
                self.err(c, "'%s' %s adi olamaz (degisken/fonksiyon/Sound/ayrilmis kelime ile ayni)"
                         % (nm, what))
            name = nm
        else:
            self.err(c, '%s adi (ornek Button_1), tirnakli ad ya da #s chr_dizisi bekleniyordu' % what)
        if name not in table:
            if len(table) >= 32:
                self.err(c, 'en fazla 32 farkli %s adi kullanilabilir' % what)
            table[name] = len(table)
        return str(table[name])

    def name_table(self, table):
        names = [''] * len(table)
        for k, v in table.items():
            names[v] = k
        return ', '.join(c_string(k.encode('latin-1')) for k in names) if names else '""'

    def b_Button(self, c, ctx):
        self.argc(c, 7, 7)
        slot = self.named_ref(c.args[6], c, self.buttons, 'sgs_btn_find', 'buton', create=True)
        self.use('button')
        txt = c.args[5].expr
        if txt.kind != 'str' and not (txt.kind == 'var' and self.sym(txt.name, txt.line).is_chr_array):
            self.err(c, 'Button yazisi metin ("..") ya da chr dizisi olmali')
        return self.S(['sgs_button(%s, %s, %s, %s, %s, %s, %s);' % (
            slot, self.na(c, 0), self.na(c, 1), self.na(c, 2), self.na(c, 3),
            self.na(c, 4), self.str_src(txt))])

    def _btn_query(self, c, fn):
        self.argc(c, 1, 1)
        slot = self.named_ref(c.args[0], c, self.buttons, 'sgs_btn_find', 'buton')
        self.use('button')
        return self.X('%s(%s)' % (fn, slot), (32, True))

    def b_Button_x(self, c, ctx):
        return self._btn_query(c, 'sgs_button_x')

    def b_Button_y(self, c, ctx):
        return self._btn_query(c, 'sgs_button_y')

    def b_Button_width(self, c, ctx):
        return self._btn_query(c, 'sgs_button_w')

    def b_Button_height(self, c, ctx):
        return self._btn_query(c, 'sgs_button_h')

    # ---- Add_Data("dosya.h", x, y, Ad) / DEL_Data(Ad, RENK): diskteki .h grafigini ciz / sil ----
    def _add_data(self, c, drive):
        self.argc(c, 4, 4)
        fe = c.args[0].expr
        fname = c_string(fe.val) if fe.kind == 'str' else self.str_src(fe)
        slot = self.named_ref(c.args[3], c, self.datas, 'sgs_dat_find', 'grafik', create=True)
        self.use('data')
        return self.S(['sgs_data_add(%s, %d, %s, %s, %s);' % (
            slot, drive, fname, self.na(c, 1), self.na(c, 2))])

    def b_Add_Data(self, c, ctx):
        return self._add_data(c, 0)

    def b_Add_Data2(self, c, ctx):
        return self._add_data(c, 1)

    def b_DEL_Data(self, c, ctx):
        self.argc(c, 2, 2)
        slot = self.named_ref(c.args[0], c, self.datas, 'sgs_dat_find', 'grafik')
        self.use('data')
        return self.S(['sgs_data_del(%s, %s);' % (slot, self.na(c, 1))])

    # ---- linkli yazi: TXT_Auto(satir, sutun, "yazi", Fonksiyon) ----
    def b_TXT_Auto(self, c, ctx):
        self.argc(c, 4, 4)
        txt = c.args[2].expr
        if txt.kind != 'str' and not (txt.kind == 'var' and self.sym(txt.name, txt.line).is_chr_array):
            self.err(c, 'TXT_Auto yazisi metin ("..") ya da chr dizisi olmali')
        fe = c.args[3].expr
        if fe.kind != 'var' or fe.name not in self.funcs:
            self.err(c, 'TXT_Auto son parametresi tanimli bir U0 fonksiyonun adi olmali')
        fn = self.funcs[fe.name]
        if fn.ret != 'U0' or fn.params:
            self.err(c, "TXT_Auto fonksiyonu '%s' parametresiz bir U0 fonksiyon olmali" % fe.name)
        if len(self.txt_sites) >= 32:
            self.err(c, 'en fazla 32 TXT_Auto kullanilabilir')
        site = len(self.txt_sites)
        self.txt_sites.append(fn.cname)
        self.uses_txt = True
        self.use('txt')
        return self.S(['sgs_txt_add(%d, %s, %s, %s);' % (
            site, self.na(c, 0), self.na(c, 1), self.str_src(txt))])

    def b_TXT_Auto_DEL(self, c, ctx):
        self.argc(c, 2, 2)
        e = c.args[0].expr
        ok = (e.kind == 'var' and e.name.lower() == 'all' and e.name not in self.syms) or \
             (e.kind == 'str' and e.val.lower() == b'all')
        if not ok:
            self.err(c, 'TXT_Auto_DEL(all, RENK): su an yalnizca all (tumu) desteklenir')
        self.uses_txt = True
        self.use('txt')
        return self.S(['sgs_txt_del_all(%s);' % self.na(c, 1)])

    def b_Button_del(self, c, ctx):
        self.argc(c, 2, 2)
        slot = self.named_ref(c.args[0], c, self.buttons, 'sgs_btn_find', 'buton')
        self.use('button')
        return self.S(['sgs_button_del(%s, %s);' % (slot, self.na(c, 1))])

    # ---- klavye imleci ----
    def b_KbOff(self, c, ctx):
        self.argc(c, 0, 0)
        return self.S(['sys_kbcursor(0);'])

    def b_KbLoc(self, c, ctx):
        self.argc(c, 1, 1)
        e = c.args[0].expr
        if e.kind != 'var' or e.name not in ('x', 'y', 'X', 'Y'):
            self.err(c, 'KbLoc(x) (sutun) ya da KbLoc(y) (satir) seklinde yazin')
        self.use('kbloc')
        return self.X('sgs_kbloc(%d)' % (0 if e.name in ('x', 'X') else 1), (32, False))

    def b_Kb_Loc(self, c, ctx):
        return self.b_KbLoc(c, ctx)

    # ---- ScrPrnt(@dosya): ekran yazisini dosyaya ----
    def b_ScrPrnt(self, c, ctx):
        self.argc(c, 1, 1)
        h = c.args[0].expr
        if h.kind != 'handle':
            self.err(c, 'ScrPrnt(@dosya) biciminde yazin')
        hn = self.handle(h.name)
        self.use('scrprnt')
        return self.S(['sgs_scrprnt(&%s, %d);' % (hn, 1 if self.app_mode == 'banner' else 0)])

    # ---- PrntScr: ScrPrnt'in tersi; dosyadaki tum yaziyi ekrana (kendi penceresine) basar ----
    #   PrntScr(@d1)  |  PrntScr(FILE "B.TXT")  |  PrntScr(FILE2 "B.TXT")  |  PrntScr(#s, ad)
    def b_PrntScr(self, c, ctx):
        self.argc(c, 1, 1)
        a = c.args[0]
        e = a.expr
        self.use('prntscr')
        if e.kind == 'handle':
            return self.S(['sgs_prntscr_file(&%s);' % self.handle(e.name)])
        if a.mark in ('file1', 'file2'):
            return self.S(['sgs_prntscr_disk(%d, %s);' % (1 if a.mark == 'file2' else 0, self.name_src(e))])
        if e.kind == 'var' and a.mark in (None, 's') and self.sym(e.name, e.line).is_chr_array:
            return self.S(['sgs_prntscr_disk(0, %s);' % self.str_src(e)])
        self.err(c, 'PrntScr(@dosya) | PrntScr(FILE "AD.TXT") | PrntScr(FILE2 "AD.TXT") | '
                    'PrntScr(#s, degisken) biciminde yazin')

    # ---- PrntScr_NumOne(@dosya): numarali maddeleri sirayla basar (her cagri bir sonraki madde) ----
    def b_PrntScr_NumOne(self, c, ctx):
        self.argc(c, 1, 2)
        e = c.args[0].expr
        if e.kind != 'handle':
            self.err(c, 'PrntScr_NumOne(@dosya) ya da PrntScr_NumOne(@dosya, n) biciminde yazin')
        hn = self.handle(e.name)
        self.use('numone')
        if len(c.args) == 2:          # n. madde (1'den baslar; madde sayisini asarsa basa sarar)
            return self.S(['sgs_prnumone_at(&%s, %s);' % (hn, self.na(c, 1))])
        return self.S(['sgs_prnumone(&%s);' % hn])

    # ---- PrntScrOff(): kaydirmali goruntuleyiciyi kapat (ekrandaki yazi kalir) ----
    def b_PrntScrOff(self, c, ctx):
        self.argc(c, 0, 0)
        if self.app_win is None:
            return self.S([])          # LEFT/RIGHT penceresi disinda goruntuleyici yok
        self.use('prntscr')
        return self.S(['sgs_pv_off();'])

    # ---- dosya ----
    def name_src(self, e):
        if e.kind == 'str':
            return c_string(e.val)
        return self.str_src(e)

    def b_open(self, c, ctx):
        self.argc(c, 3, 4)
        h = c.args[0].expr
        if h.kind != 'handle':
            self.err(c, 'open(@dosya, "ad", a/w/r) biciminde yazin')
        hn = self.handle(h.name)
        name = self.name_src(c.args[1].expr)
        m = c.args[2].expr
        mode = None
        if m.kind == 'var':
            mode = m.name
        elif m.kind == 'str' and len(m.val) == 1:
            mode = chr(m.val[0])
        if mode not in ('a', 'w', 'r'):
            self.err(c, 'dosya modu a, w ya da r olmali')
        drive = '0'
        if len(c.args) == 4:
            d = c.args[3].expr
            if d.kind == 'num':
                if d.value not in (1, 2):
                    self.err(c, 'disk numarasi 1 (birincil) ya da 2 (ikincil) olmali')
                drive = str(d.value - 1)
            else:
                drive = sub1(self.na(c, 3))
        return self.S(['sgs_fopen(&%s, %s, SGS_FM_%s, %s);' % (hn, name, mode.upper(), drive)])

    def b_close(self, c, ctx):
        self.argc(c, 1, 1)
        h = c.args[0].expr
        if h.kind != 'handle':
            self.err(c, 'close(@dosya) biciminde yazin')
        return self.S(['sgs_fclose(&%s);' % self.handle(h.name)])

    def b_del(self, c, ctx):
        self.argc(c, 1, 2)
        drive = '0'
        if len(c.args) == 2:
            d = c.args[1].expr
            drive = str(d.value - 1) if d.kind == 'num' else sub1(self.na(c, 1))
        return self.S(['sys_fdelete(%s, %s);' % (drive, self.name_src(c.args[0].expr))])

    # ---------------------------------------------------------------- cikti
    def const_init(self, n, fl=False):
        if n.kind == 'arrlit':
            return '{ ' + ', '.join(self.const_init(i, fl) for i in n.items) + ' }'
        if fl:
            if n.kind == 'num':
                return '0x%08XU' % f32_bits(float(n.value))
            if n.kind == 'fnum':
                return '0x%08XU' % n.bits
            if n.kind == 'un' and n.op == '-' and n.e.kind in ('num', 'fnum'):
                b = n.e.bits if n.e.kind == 'fnum' else f32_bits(float(n.e.value))
                return '0x%08XU' % (b ^ 0x80000000)
            self.err(n, 'FL dizisinin baslangic degerleri sabit sayi olmali')
        if n.kind == 'fnum' or (n.kind == 'un' and n.op == '-' and n.e.kind == 'fnum'):
            self.err(n, 'ondalikli deger tamsayi dizisine baslangic degeri olamaz (dizi tipi FL olmali)')
        if n.kind == 'num':
            return n.raw
        if n.kind == 'un' and n.op == '-' and n.e.kind == 'num':
            return '-' + n.e.raw
        if n.kind == 'str' and len(n.val) == 1:
            return c_char(n.val[0])
        self.err(n, 'dizi baslangic degerleri sabit sayi olmali')

    def global_decls(self):
        lines = []
        for nm, (cname, notes) in self.sounds.items():
            body = ', '.join('{ %d, %d }' % (hz, ms) for hz, ms in notes)
            lines.append('static const uint32_t %s[][2] = { %s };' % (cname, body))
        lines.extend(self.struct_typedefs())
        for inm, (tn, cn) in self.structvars.items():
            lines.append('static sgs_t_%s %s;' % (tn, cn))
        for s in self.syms.values():
            if getattr(s, 'is_member', False):
                continue
            ct = TYPEINFO[s.tname][2]
            if s.is_chr_array:
                dims = '[%d]' % (s.dims[0] + 1)
            else:
                dims = ''.join('[%d]' % d for d in s.dims)
            init = ''
            if s.name in self.init_of:
                if s.is_chr_array:
                    self.err(s.line, 'chr dizisine baslangic degeri icin PUTS kullanin')
                init = ' = ' + self.const_init(self.init_of[s.name], s.tname == 'FL')
            lines.append('static %s %s%s%s;' % (ct, s.cname, dims, init))
        for hn in self.handles.values():
            lines.append('static sgs_file_t %s;' % hn)
        return lines

    def quit_code(self):
        L = ['/* programi bitir: temizlik + sys_exit */',
             'static void sgs_quit(void) {']
        if self.uses_beep:
            L.append('    sys_snd_stop();')
        if self.app_mode != 'shell':
            L.append('    sys_kbcursor(0);')
        if self.app_mode == 'banner':
            L.append('    if (sgs_mid >= 0) sys_marquee_destroy(sgs_mid);')
        if self.uses_view:
            L.append('    sgs_pv_off();')
        L.append('    sys_kbd_unfocus();')
        if self.app_win is not None:
            L.append('    if (sgs_win_ok) sys_win_release(); else sys_hud_show();')
        elif self.app_mode != 'shell':
            L.append('    sys_hud_show();')
        L.append('    sys_exit(0);')
        L.append('}')
        return '\n'.join(L) + '\n'

    def banner_setup(self):
        """banner renk/baslik hesabi (degiskenli app icin calisma zamaninda)"""
        L = []
        if self.app_color_kind == 'num':
            L.append('    sgs_ban_col = (int)((%s) & 255);' % self.app_color_code)
            L.append('    sgs_ban_fg = sgs_ban_col < %d ? sgs_ban_fgtab[sgs_ban_col] : 0;' % len(PALETTE))
        elif self.app_color_kind == 'str':
            L.append('    sgs_ban_col = sgs_color_by_name(%s);' % self.app_color_sym.cname)
            L.append('    if (sgs_ban_col < 0) sgs_ban_col = 10;      /* bilinmeyen renk adi: yesil */')
            L.append('    sgs_ban_fg = sgs_ban_col < %d ? sgs_ban_fgtab[sgs_ban_col] : 0;' % len(PALETTE))
        if self.app_title_var is not None:
            L.append('    sgs_ban_title(sgs_ban_txt, %s);' % self.app_title_var.cname)
        return L

    def banner_title_c(self):
        if self.app_title_var is not None:
            return 'sgs_ban_txt'
        title = b'PROGRAM - ' + self.app_title.upper()
        if len(title) > 63:
            title = title[:63]
            NOTES.append('app() basligi 63 karakterde kesildi.')
        return c_string(title)

    def prologue(self):
        m = self.app_mode
        L = []
        if m == 'shell':
            return L
        L.append('    tkos_fb_info_t sgs_info;')
        L.append('')
        if m == 'banner':
            L.extend(self.banner_setup())

        def fullscreen(ind):
            P = []
            P.append(ind + 'sys_hud_hide();')
            P.append(ind + 'sys_fb_info(&sgs_info);')
            P.append(ind + 'sys_fb_fillrect(0, 0, sgs_info.w, sgs_info.h, 15);')
            if m == 'banner':
                P.append(ind + 'sys_fb_fillrect(0, 0, sgs_info.w, SGS_BANNER_H, SGS_BANNER_COL);')
                P.append(ind + 'sgs_mid = sys_marquee_create(0, 0, (int)sgs_info.w, SGS_BANNER_H,')
                P.append(ind + '                             %s, SGS_BANNER_FG, SGS_BANNER_COL, 8);' % self.banner_title_c())
                P.append(ind + 'sys_con_setcursor(0, 1);')
            else:
                P.append(ind + 'sys_con_setcursor(0, 0);')
            return P

        if self.app_win is None:
            L.extend(fullscreen('    '))
        else:
            L.append('    sgs_win_ok = (sys_win_claim(%d, &sgs_win) == 0);' % self.app_win)
            L.append('    if (sgs_win_ok) {')
            L.append('        /* %s pencere: baska shell penceresi bosaltildi, konsol konumlari tum ekran endeksli */' %
                     ('LEFT' if self.app_win == 0 else 'RIGHT'))
            L.append('        sys_fb_fillrect(sgs_win.mx, sgs_win.my, sgs_win.mw, SGS_BANNER_H, SGS_BANNER_COL);')
            L.append('        sgs_mid = sys_marquee_create(sgs_win.mx, sgs_win.my, sgs_win.mw, SGS_BANNER_H,')
            L.append('                                     %s, SGS_BANNER_FG, SGS_BANNER_COL, 8);' % self.banner_title_c())
            L.append('        sys_con_setcursor(sgs_win.col0, sgs_win.row0);')
            L.append('    } else {              /* pencere alinamadi: tam ekran calis */')
            L.extend(fullscreen('        '))
            L.append('    }')
        L.append('    sys_con_setcolor(0, 15);')
        L.append('    sys_kbcursor(1);          /* varsayilan: klavye imleci acik (KbOff() ile kapanir) */')
        return L

    def assemble(self, main_buf):
        out = []
        out.append('/*')
        out.append(' * %s' % os.path.basename(self.fname).replace('.sgs', '.c'))
        out.append(' * SignumScript cevirici (sgsc.py) tarafindan %s dosyasindan uretildi.' %
                   os.path.basename(self.fname))
        out.append(' * Elle degistirmeyin: .sgs dosyasini duzenleyip yeniden cevirin.')
        out.append(' */')
        out.append('#include "tkx_abi.h"')
        out.append('')
        # kaydirmali PrntScr: yalniz LEFT/RIGHT penceresinde PrntScr kullanan programlarda
        self.uses_view = self.app_win is not None and 'prntscr' in self.used
        poll = []
        if 'numone' in self.used:
            out.append('#define SGS_NUMONE 1')
            out.append('static unsigned long sgs_clr_epoch;      /* clear() sayaci (PrntScr_NumOne bos satir kurali) */')
        if self.uses_txt:
            out.append('#define SGS_TXT 1')
            out.append('static void sgs_txt_poll(void);')
            poll.append('sgs_txt_poll();')
        if self.uses_view:
            out.append('#define SGS_VIEW 1')
            for nm in VIEW_KEY_NAMES:
                out.append('#define SGS_KEY_%s 0x%02X' % (nm, VIEW_KEYS[nm]))
            out.append('static int sgs_pk = -1;            /* geri itilen tus (-1: yok) */')
            out.append('static int sgs_pv_on = 0;          /* kaydirmali goruntuleyici acik mi */')
            out.append('static int sgs_pv_scroll_key(char c);')
            out.append('static void sgs_pv_off(void);')
            out.append('/* goruntuleyici aciksa bekleyen kaydirma tuslarini isler; baska tusu programa birakir */')
            out.append('static void sgs_view_poll(void) {')
            out.append('    while (sgs_pv_on && sgs_pk < 0 && sys_kbhit()) {')
            out.append('        char c = sys_getc();')
            out.append('        if (!sgs_pv_scroll_key(c)) sgs_pk = (unsigned char)c;')
            out.append('    }')
            out.append('}')
            out.append('static int sgs_kbhit(void) { sgs_view_poll(); return sgs_pk >= 0 || sys_kbhit(); }')
            out.append('static char sgs_getc(void) {')
            out.append('    if (sgs_pk >= 0) { char c = (char)sgs_pk; sgs_pk = -1; return c; }')
            out.append('    return sys_getc();')
            out.append('}')
            poll.append('sgs_view_poll();')
        else:
            out.append('#define sgs_kbhit() sys_kbhit()')
            out.append('#define sgs_getc() sys_getc()')
        if poll:
            out.append('#define SGS_POLL 1                  /* bekleme dongulerinde SGS_YIELD() ile tus/fare kontrolu */')
            out.append('#define SGS_YIELD() do { sys_yield(); %s } while (0)' % ' '.join(poll))
        else:
            out.append('#define SGS_YIELD() sys_yield()')
        out.append('')
        if self.app_mode == 'banner':
            out.append('#define SGS_BANNER_H 8')
            if self.app_color_kind is not None:
                out.append('static int sgs_ban_col = 10, sgs_ban_fg = 15;   /* app(): degiskenli renk */')
                out.append('static const unsigned char sgs_ban_fgtab[%d] = { %s };' % (
                    len(PALETTE), ', '.join(str(text_color_for(i)) for i in range(len(PALETTE)))))
                out.append('#define SGS_BANNER_COL sgs_ban_col')
                out.append('#define SGS_BANNER_FG sgs_ban_fg')
            elif self.app_color is None:
                out.append('#define SGS_BANNER_COL 10')
                out.append('#define SGS_BANNER_FG 15')
            else:
                out.append('#define SGS_BANNER_COL %d' % self.app_color)
                out.append('#define SGS_BANNER_FG %d' % text_color_for(self.app_color))
            if self.app_title_var is not None:
                out.append('static char sgs_ban_txt[80];                    /* app(): degiskenli baslik */')
            out.append('')
        if self.app_win is not None or 'prntscr' in self.used or 'scrprnt' in self.used \
                or 'numone' in self.used:
            out.append('/* LEFT/RIGHT penceresi (app 3. parametresi); pencere yoksa sgs_win_ok = 0 */')
            out.append('static tkos_win_t sgs_win;')
            out.append('static int sgs_win_ok = 0;')
            out.append('')

        # runtime parcalari (kullanilanlar + bagimliliklari)
        self.use('quit')
        want = set()

        def need(nm):
            if nm in want:
                return
            want.add(nm)
            for d in RUNTIME_DEPS.get(nm, ()):
                need(d)
        for nm in list(self.used):
            need(nm)
        if self.uses_view:
            need('prview')
        if 'clear' in want and self.app_mode == 'banner':
            need('color')
        if 'quit' in want:
            want.discard('quit')

        if want:
            out.append('/* ---------------- calisma zamani (runtime) yardimcilari ---------------- */')
        for nm, code in RUNTIME:
            if nm in want:
                if nm == 'clear':
                    code = CLEAR_PLAIN
                    if self.app_mode == 'banner':
                        code = CLEAR_BANNER_WIN if self.app_win is not None else CLEAR_BANNER
                if nm == 'colname':
                    code = code.replace('@@NPAL@@', str(len(PALETTE))).replace(
                        '@@COLNAMES@@', ', '.join('"%s"' % k for k in COLORS.keys()))
                if nm == 'txt':
                    code = code.replace('@@NTXT@@', str(max(1, len(self.txt_sites))))
                if nm == 'button':
                    code = code.replace('@@NBTN@@', str(max(1, len(self.buttons))))
                    code = code.replace('@@FGTAB@@', ', '.join(
                        str(text_color_for(i)) for i in range(len(PALETTE))))
                    code = code.replace('@@NPAL@@', str(len(PALETTE)))
                    code = code.replace('@@BTNNAMES@@', self.name_table(self.buttons))
                if nm == 'data':
                    code = code.replace('@@NDAT@@', str(max(1, len(self.datas))))
                    code = code.replace('@@DATNAMES@@', self.name_table(self.datas))
                out.append(code)
        if self.app_mode == 'banner':
            out.append('static int sgs_mid = -1;   /* marquee numarasi */')
            out.append('')
        out.append(self.quit_code())

        decls = self.global_decls()
        if decls:
            out.append('/* ---------------- degiskenler (hepsi global) ---------------- */')
            out.extend(decls)
            out.append('')
        if self.protos:
            out.append('/* ---------------- fonksiyonlar ---------------- */')
            out.extend(self.protos)
            out.append('')
        if self.uses_txt:
            out.append('/* TXT_Auto: cift tiklaninca cagrilacak fonksiyonlar */')
            out.append('static void sgs_txt_call(int id) {')
            out.append('    switch (id) {')
            for k, cn in enumerate(self.txt_sites):
                out.append('    case %d: %s(); break;' % (k, cn))
            out.append('    default: break;')
            out.append('    }')
            out.append('}')
            out.append('')
        if self.protos:
            out.extend(self.func_text)

        out.append('/* ---------------- program ---------------- */')
        out.append('void tkx_main(void) {')
        pro = [] if self.app_dynamic else self.prologue()
        if pro:
            out.extend(pro)
            out.append('')
        out.extend(main_buf)
        out.append('')
        out.append('    sgs_quit();')
        out.append('}')
        return '\n'.join(out) + '\n'


# ===========================================================================
# 4) RUNTIME PARCALARI (uretilen C dosyasina gomulur; sadece kullanilanlar)
#    NOT: Hicbir yerde 64-bit '/' veya '%' kullanilmaz (libgcc yok!);
#    bellek doldurma/kopyalama dongulerinde volatile var ki derleyici bunlari
#    memset/memcpy cagrisina cevirmesin (TKX'te libc yok).
# ===========================================================================

CLEAR_BANNER = r'''static void sgs_clear(void) {
#ifdef SGS_NUMONE
    sgs_clr_epoch++;        /* PrntScr_NumOne: temizlikten sonraki ilk madde bos satirsiz baslar */
#endif
    tkos_fb_info_t i;
    sys_fb_info(&i);
    sys_fb_fillrect(0, SGS_BANNER_H, i.w, i.h - SGS_BANNER_H, sgs_bg);
    sys_con_setcursor(0, 1);
}
'''

CLEAR_BANNER_WIN = r'''static void sgs_clear(void) {
#ifdef SGS_NUMONE
    sgs_clr_epoch++;        /* PrntScr_NumOne: temizlikten sonraki ilk madde bos satirsiz baslar */
#endif
#ifdef SGS_VIEW
    sgs_pv_off();           /* kaydirmali goruntuleyici varsa kapanir */
#endif
    if (sgs_win_ok) {       /* yalnizca kendi penceresini temizler */
        sys_fb_fillrect(sgs_win.col0 * 8, sgs_win.row0 * 8, sgs_win.cols * 8, sgs_win.rows * 8, sgs_bg);
        sys_con_setcursor(sgs_win.col0, sgs_win.row0);
    } else {
        tkos_fb_info_t i;
        sys_fb_info(&i);
        sys_fb_fillrect(0, SGS_BANNER_H, i.w, i.h - SGS_BANNER_H, sgs_bg);
        sys_con_setcursor(0, 1);
    }
}
'''

CLEAR_PLAIN = r'''static void sgs_clear(void) {
#ifdef SGS_NUMONE
    sgs_clr_epoch++;        /* PrntScr_NumOne: temizlikten sonraki ilk madde bos satirsiz baslar */
#endif
    sys_con_clear();
}
'''

RUNTIME = [
    ('zero', r'''static void sgs_zero(void *p, unsigned long n) {
    volatile unsigned char *q = (volatile unsigned char *)p;
    while (n--) *q++ = 0;
}
'''),
    ('slen', r'''static unsigned long sgs_slen(const char *s) {
    unsigned long n = 0;
    while (s[n]) n++;
    return n;
}
'''),
    ('scopy', r'''/* metni mantiksal kapasiteye (cap) kadar kopyala, kalan kismi sifirla */
static void sgs_scopy(char *dst, unsigned long cap, const char *src) {
    unsigned long i = 0;
    while (i < cap && src[i]) { dst[i] = src[i]; i++; }
    while (i <= cap) { dst[i] = 0; i++; }
}
'''),
    ('scmp', r'''static int sgs_scmp(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return (int)(unsigned char)*a - (int)(unsigned char)*b;
}
'''),
    ('div32', r'''/* sifira bolme sistemi cokertir (#DE); burada sonuc 0 olur */
static unsigned long sgs_divu32(unsigned long a, unsigned long b) {
    return b ? a / b : 0;
}
static long sgs_divi32(long a, long b) {
    if (b == 0) return 0;
    if (b == -1) return -a;
    return a / b;
}
'''),
    ('div64', r'''/* 32-bit derlemede libgcc yok: 64-bit bolmeyi kendimiz yapiyoruz */
static uint64_t sgs_udivmod64(uint64_t n, uint64_t d, uint64_t *rem) {
    uint64_t q = 0, r = 0;
    int i;
    if (d == 0) { if (rem) *rem = 0; return 0; }
    if ((uint32_t)(n >> 32) == 0 && (uint32_t)(d >> 32) == 0) {
        uint32_t n32 = (uint32_t)n, d32 = (uint32_t)d;
        if (rem) *rem = n32 % d32;
        return n32 / d32;
    }
    for (i = 63; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1);
        if (r >= d) { r -= d; q |= (uint64_t)1 << i; }
    }
    if (rem) *rem = r;
    return q;
}
static uint64_t sgs_divu64(uint64_t a, uint64_t b) {
    return sgs_udivmod64(a, b, 0);
}
static int64_t sgs_divi64(int64_t a, int64_t b) {
    int neg = 0;
    uint64_t ua, ub, q;
    if (a < 0) { neg = !neg; ua = (uint64_t)0 - (uint64_t)a; } else ua = (uint64_t)a;
    if (b < 0) { neg = !neg; ub = (uint64_t)0 - (uint64_t)b; } else ub = (uint64_t)b;
    q = sgs_udivmod64(ua, ub, 0);
    return neg ? (int64_t)((uint64_t)0 - q) : (int64_t)q;
}
'''),
    ('u2s', r'''/* sayiyi yaziya cevir; buf en az 24 bayt; donen isaretci buf icinde */
static char *sgs_u2s(uint64_t v, char *buf) {
    int i = 23;
    buf[i] = 0;
    if (v == 0) { buf[--i] = '0'; return buf + i; }
    if ((uint32_t)(v >> 32) == 0) {
        uint32_t w = (uint32_t)v;
        while (w > 0) { buf[--i] = (char)('0' + w % 10); w /= 10; }
    } else {
        while (v > 0) {
            uint64_t r;
            v = sgs_udivmod64(v, 10, &r);
            buf[--i] = (char)('0' + (uint32_t)r);
        }
    }
    return buf + i;
}
static char *sgs_i2s(int64_t v, char *buf) {
    if (v < 0) {
        char *p = sgs_u2s((uint64_t)0 - (uint64_t)v, buf);
        *--p = '-';
        return p;
    }
    return sgs_u2s((uint64_t)v, buf);
}
'''),
    ('put_num', r'''static void sgs_put_u(uint64_t v) { char b[24]; sys_write(sgs_u2s(v, b)); }
static void sgs_put_i(int64_t v) { char b[24]; sys_write(sgs_i2s(v, b)); }
'''),
    ('u2x', r'''/* sayiyi 0x.. (bits=4, onaltilik) ya da 0b.. (bits=1, ikilik) yaziya cevir; buf en az 72 bayt */
static char *sgs_u2base(uint64_t v, char *buf, int bits) {
    int i = 71;
    buf[i] = 0;
    if (v == 0) buf[--i] = '0';
    while (v) { buf[--i] = "0123456789ABCDEF"[(unsigned)(v & (bits == 4 ? 15 : 1))]; v >>= bits; }
    buf[--i] = (char)(bits == 4 ? 'x' : 'b');
    buf[--i] = '0';
    return buf + i;
}
'''),
    ('put_hex', r'''static void sgs_put_x(uint64_t v) { char b[72]; sys_write(sgs_u2base(v, b, 4)); }
static void sgs_put_b(uint64_t v) { char b[72]; sys_write(sgs_u2base(v, b, 1)); }
'''),
    ('color', r'''static unsigned long sgs_bg = 15;   /* o anki zemin rengi */
static unsigned long sgs_fg = 0;    /* o anki yazi rengi */
static void sgs_color(unsigned long fg, unsigned long bg) {
    sgs_bg = bg;
    sgs_fg = fg;
    sys_con_setcolor(fg, bg);
}
'''),
    ('clear', ''),
    ('square', r'''static void sgs_square(unsigned long x, unsigned long y, unsigned long s, unsigned long c) {
    sys_fb_fillrect(x, y, s, s, c);
}
'''),
    ('wait', r'''/* bekleme: TXT_Auto / kaydirmali PrntScr varsa beklerken de onlari isler */
static void sgs_wait_ms(unsigned long ms) {
#ifdef SGS_POLL
    unsigned long end = sys_uptime_ms() + ms;
    while ((long)(sys_uptime_ms() - end) < 0) { SGS_YIELD(); }
#else
    sys_sleep_ms(ms);
#endif
}
'''),
    ('keywait', r'''/* tus gelene kadar bekler (TXT_Auto / kaydirmali PrntScr varsa beklerken onlari da isler) */
static char sgs_key_wait(void) {
#ifdef SGS_POLL
    while (!sgs_kbhit()) { SGS_YIELD(); }
#endif
    return sgs_getc();
}
'''),
    ('sounds', r'''/* melodi: { Hz, ms } ciftleri; Hz == 0 sessizlik (rest). Notalar arasi 20 ms bosluk. */
static void sgs_sounds(const uint32_t (*m)[2], unsigned long n) {
    unsigned long i;
    for (i = 0; i < n; i++) {
        if (m[i][0]) sys_snd_freq(m[i][0]); else sys_snd_stop();
        sgs_wait_ms(m[i][1]);
        sys_snd_stop();
        sgs_wait_ms(20);
    }
}
'''),
    ('kbloc', r'''/* klavye imlecinin (konsol imleci) konumu: 0 = sutun, 1 = satir */
static unsigned long sgs_kbloc(int which) {
    unsigned long c = 0, r = 0;
    sys_con_getcursor(&c, &r);
    return which ? r : c;
}
'''),
    ('button', r'''/* ---- butonlar: kayit (arkaplandaki isim) + dolu dikdortgen + ortalanmis yazi ---- */
typedef struct { long x, y, w, h; int on; } sgs_btn_t;
static sgs_btn_t sgs_btns[@@NBTN@@];
static const char *const sgs_btn_names[@@NBTN@@] = { @@BTNNAMES@@ };
/* zemin rengine gore okunakli yazi rengi (0 siyah / 15 beyaz) */
static const unsigned char sgs_btn_fg[@@NPAL@@] = { @@FGTAB@@ };
/* calisma zamaninda ada gore slot bul (#s degisken); yoksa -1 */
static int sgs_btn_find(const char *s) {
    int i;
    for (i = 0; i < @@NBTN@@; i++)
        if (sgs_scmp(sgs_btn_names[i], s) == 0) return i;
    return -1;
}
static void sgs_button(int id, long x, long y, long w, long h, unsigned long color, const char *text) {
    unsigned long n = 0, tw, fg = 0;
    if (w < 1 || h < 1 || x < 0 || y < 0) return;
    sgs_btns[id].x = x; sgs_btns[id].y = y;
    sgs_btns[id].w = w; sgs_btns[id].h = h;
    sgs_btns[id].on = 1;
    sys_fb_fillrect(x, y, w, h, color);
    while (text[n] && text[n] != '\n') n++;
    tw = n * 8;
    if (tw > (unsigned long)w) { n = (unsigned long)w / 8; tw = n * 8; }
    if (n == 0 || h < 8) return;
    if (color < @@NPAL@@) fg = sgs_btn_fg[color];
    sys_fb_text(x + ((unsigned long)w - tw) / 2, y + ((unsigned long)h - 8) / 2,
                text, fg, color, tw);
}
static long sgs_button_x(int id) { return (id >= 0 && sgs_btns[id].on) ? sgs_btns[id].x : 0; }
static long sgs_button_y(int id) { return (id >= 0 && sgs_btns[id].on) ? sgs_btns[id].y : 0; }
static long sgs_button_w(int id) { return (id >= 0 && sgs_btns[id].on) ? sgs_btns[id].w : 0; }
static long sgs_button_h(int id) { return (id >= 0 && sgs_btns[id].on) ? sgs_btns[id].h : 0; }
static void sgs_button_del(int id, unsigned long color) {
    if (id < 0 || !sgs_btns[id].on) return;
    sys_fb_fillrect(sgs_btns[id].x, sgs_btns[id].y, sgs_btns[id].w, sgs_btns[id].h, color);
    sgs_btns[id].on = 0;
}
'''),
    ('txt', r'''/* ---- linkli yazilar (TXT_Auto): mavi zemin, beyaz yazi; cift sol tikta fonksiyon calisir ---- */
typedef struct { unsigned long col, row, len; int on; } sgs_txt_t;
static sgs_txt_t sgs_txts[@@NTXT@@];
static unsigned long sgs_txt_seq = 0;
static int sgs_txt_ready = 0;
static int sgs_txt_busy = 0;
static void sgs_txt_call(int id);
static void sgs_txt_add(int id, unsigned long row, unsigned long col, const char *text) {
    unsigned long n = 0;
    long mx, my;
    if (!sgs_txt_ready) {                 /* ilk kullanimdan onceki cift tiklar sayilmaz */
        sgs_txt_seq = sys_mouse_dclick(&mx, &my);
        sgs_txt_ready = 1;
    }
    while (text[n] && text[n] != '\n') n++;
    sgs_txts[id].col = col; sgs_txts[id].row = row;
    sgs_txts[id].len = n; sgs_txts[id].on = 1;
    sys_con_print_at(col, row, text, 15, 9);
}
/* TXT_Auto_DEL(all, RENK): tum linkli yazilari ekrandan sil (RENK ile doldur) ve tiklama takibini bitir */
static void sgs_txt_del_all(unsigned long color) {
    unsigned long c0 = 0, r0 = 0;
    int i;
    sys_con_vp_origin(&c0, &r0);
    for (i = 0; i < @@NTXT@@; i++) {
        if (!sgs_txts[i].on) continue;
        sys_fb_fillrect((c0 + sgs_txts[i].col) * 8, (r0 + sgs_txts[i].row) * 8,
                        sgs_txts[i].len * 8, 8, color);
        sgs_txts[i].on = 0;
    }
}
static void sgs_txt_poll(void) {
    unsigned long seq, c0 = 0, r0 = 0;
    long mx = 0, my = 0;
    int i;
    if (sgs_txt_busy || !sgs_txt_ready) return;
    seq = sys_mouse_dclick(&mx, &my);
    if (seq == sgs_txt_seq) return;
    sgs_txt_seq = seq;
    sys_con_vp_origin(&c0, &r0);
    for (i = 0; i < @@NTXT@@; i++) {
        long x0, y0;
        if (!sgs_txts[i].on) continue;
        x0 = (long)((c0 + sgs_txts[i].col) * 8);
        y0 = (long)((r0 + sgs_txts[i].row) * 8);
        if (mx >= x0 && mx < x0 + (long)(sgs_txts[i].len * 8) && my >= y0 && my < y0 + 8) {
            sgs_txt_busy = 1;
            sgs_txt_call(i);
            sgs_txt_busy = 0;
            break;
        }
    }
}
'''),
    ('fsize_str', r'''/* FileSize: "123 B" / "1.5 KB" / "30 MB" (tek ondalik; tam ise ondalik yok); dosya yoksa bos metin */
static void sgs_filesize_str(char *dst, unsigned long cap, unsigned long drive, const char *name) {
    char num[24], out[40];
    long sz = sys_fsize(drive, name);
    uint64_t v;
    uint32_t t, ip, fp;
    const char *unit, *q;
    unsigned long n = 0;
    if (sz < 0) { sgs_scopy(dst, cap, ""); return; }
    v = (uint64_t)(unsigned long)sz;
    if (v < 1024) { t = (uint32_t)v * 10; unit = " B"; }
    else {
        t = (uint32_t)(((v << 3) + (v << 1) + 512) >> 10);          /* KB, onda bir hassasiyet */
        unit = " KB";
        if (t >= 10240) { t = (uint32_t)(((v << 3) + (v << 1) + 524288) >> 20); unit = " MB"; }
    }
    ip = t / 10; fp = t % 10;
    q = sgs_u2s(ip, num);
    while (*q) out[n++] = *q++;
    if (fp) { out[n++] = '.'; out[n++] = (char)('0' + fp); }
    while (*unit) out[n++] = *unit++;
    out[n] = 0;
    sgs_scopy(dst, cap, out);
}
'''),
    ('data', r'''/* ---- Add_Data / DEL_Data: diskteki .h (logo_data.h bicimi) grafigini calisma aninda cizer ----
 * Dosyada "#define ..._W n" / "#define ..._H n" ve '{' ... '}' icinde piksel (palet) numaralari olmali. */
typedef struct { long x, y, w, h; int on; } sgs_dat_t;
static sgs_dat_t sgs_dats[@@NDAT@@];
static const char *const sgs_dat_names[@@NDAT@@] = { @@DATNAMES@@ };
static int sgs_dat_find(const char *s) {
    int i;
    for (i = 0; i < @@NDAT@@; i++)
        if (sgs_scmp(sgs_dat_names[i], s) == 0) return i;
    return -1;
}
static const char *sgs_dat_skip(const char *p) {
    for (;;) {
        while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (p[0] == '/' && p[1] == '/') { while (*p && *p != '\n') p++; continue; }
        if (p[0] == '/' && p[1] == '*') {
            p += 2;
            while (*p && !(p[0] == '*' && p[1] == '/')) p++;
            if (*p) p += 2;
            continue;
        }
        return p;
    }
}
static unsigned long sgs_dat_num(const char **pp) {
    const char *p = *pp;
    unsigned long v = 0;
    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
        p += 2;
        for (;;) {
            char c = *p;
            if (c >= '0' && c <= '9') v = v * 16 + (unsigned long)(c - '0');
            else if (c >= 'a' && c <= 'f') v = v * 16 + (unsigned long)(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') v = v * 16 + (unsigned long)(c - 'A' + 10);
            else break;
            p++;
        }
    } else {
        while (*p >= '0' && *p <= '9') { v = v * 10 + (unsigned long)(*p - '0'); p++; }
    }
    *pp = p;
    return v;
}
static int sgs_dat_ends(const char *id, unsigned long len, const char *suf) {
    unsigned long n = 0, i;
    while (suf[n]) n++;
    if (len < n) return 0;
    for (i = 0; i < n; i++) {
        char a = id[len - n + i];
        if (a >= 'a' && a <= 'z') a = (char)(a - 32);
        if (a != suf[i]) return 0;
    }
    return 1;
}
/* "#define ADI_W 100": ad _W/_WIDTH ya da _H/_HEIGHT ile bitiyorsa degeri al */
static void sgs_dat_define(const char *p, unsigned long *w, unsigned long *h) {
    const char *id;
    unsigned long len = 0, v;
    p += 7;
    while (*p == ' ' || *p == '\t') p++;
    id = p;
    while ((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_') {
        p++; len++;
    }
    while (*p == ' ' || *p == '\t') p++;
    if (*p < '0' || *p > '9') return;
    v = sgs_dat_num(&p);
    if (sgs_dat_ends(id, len, "_W") || sgs_dat_ends(id, len, "_WIDTH")) *w = v;
    else if (sgs_dat_ends(id, len, "_H") || sgs_dat_ends(id, len, "_HEIGHT")) *h = v;
}
static void sgs_dat_run(long sx, long sy, long n, unsigned long c, unsigned long fw, unsigned long fh) {
    if (n <= 0 || sy < 0 || (unsigned long)sy >= fh) return;
    if (sx < 0) { n += sx; sx = 0; }
    if (n <= 0 || (unsigned long)sx >= fw) return;
    if ((unsigned long)(sx + n) > fw) n = (long)fw - sx;
    sys_fb_fillrect(sx, sy, n, 1, c);
}
static void sgs_data_add(int id, unsigned long drive, const char *name, long x, long y) {
    long sz;
    char *buf, *q;
    const char *p;
    unsigned long w = 0, h = 0, cx = 0, cy = 0, run_c = 0, run_n = 0, run_x = 0;
    tkos_fb_info_t fi;
    if (id < 0) return;
    sz = sys_fsize(drive, name);
    if (sz <= 0) return;
    buf = (char *)sys_alloc((unsigned long)sz + 1);
    if (!buf) return;
    sz = sys_fread(drive, name, buf, (unsigned long)sz);
    if (sz <= 0) { sys_free(buf); return; }
    buf[sz] = 0;
    for (q = buf; *q && *q != '{'; q++) {
        if ((q == buf || q[-1] == '\n') && q[0] == '#' && q[1] == 'd' && q[2] == 'e' &&
            q[3] == 'f' && q[4] == 'i' && q[5] == 'n' && q[6] == 'e')
            sgs_dat_define(q, &w, &h);
    }
    if (*q != '{' || w == 0 || h == 0) { sys_free(buf); return; }
    p = q + 1;
    sys_fb_info(&fi);
    for (;;) {
        p = sgs_dat_skip(p);
        if (!*p || *p == '}') break;
        if (*p >= '0' && *p <= '9') {
            unsigned long v = sgs_dat_num(&p);
            if (run_n && v == run_c) run_n++;
            else {
                if (run_n) sgs_dat_run(x + (long)run_x, y + (long)cy, (long)run_n, run_c, fi.w, fi.h);
                run_c = v; run_x = cx; run_n = 1;
            }
            cx++;
            if (cx >= w) {
                sgs_dat_run(x + (long)run_x, y + (long)cy, (long)run_n, run_c, fi.w, fi.h);
                run_n = 0; cx = 0; cy++;
                if (cy >= h) break;
            }
        } else {
            p++;
        }
    }
    if (run_n && cy < h) sgs_dat_run(x + (long)run_x, y + (long)cy, (long)run_n, run_c, fi.w, fi.h);
    sys_free(buf);
    sgs_dats[id].x = x; sgs_dats[id].y = y;
    sgs_dats[id].w = (long)w; sgs_dats[id].h = (long)h;
    sgs_dats[id].on = 1;
}
static void sgs_data_del(int id, unsigned long color) {
    if (id < 0 || !sgs_dats[id].on) return;
    sys_fb_fillrect(sgs_dats[id].x, sgs_dats[id].y, sgs_dats[id].w, sgs_dats[id].h, color);
    sgs_dats[id].on = 0;
}
'''),
    ('line', r'''static void sgs_line(long x0, long y0, long x1, long y1, unsigned long color) {
    long dx = x1 > x0 ? x1 - x0 : x0 - x1;
    long dy = y1 > y0 ? y1 - y0 : y0 - y1;
    long sx = x0 < x1 ? 1 : -1;
    long sy = y0 < y1 ? 1 : -1;
    long err = dx - dy;
    for (;;) {
        long e2;
        if (x0 >= 0 && y0 >= 0) sys_fb_putpixel(x0, y0, color);
        if (x0 == x1 && y0 == y1) break;
        e2 = err * 2;
        if (e2 > -dy) { err -= dy; x0 += sx; }
        if (e2 < dx)  { err += dx; y0 += sy; }
    }
}
'''),
    ('screen', r'''static unsigned long sgs_screen_w(void) { tkos_fb_info_t i; sys_fb_info(&i); return i.w; }
static unsigned long sgs_screen_h(void) { tkos_fb_info_t i; sys_fb_info(&i); return i.h; }
static void sgs_fill(unsigned long color) {
    tkos_fb_info_t i;
    sys_fb_info(&i);
    sys_fb_fillrect(0, 0, i.w, i.h, color);
}
'''),
    ('key', r'''/* tus varsa oku, yoksa 0 don (beklemez) */
static char sgs_key_get(void) {
    return sgs_kbhit() ? sgs_getc() : 0;
}
'''),
    ('mouse', r'''static long sgs_mouse_x(void) { tkos_mouse_state_t m; sys_mouse_state(&m); return m.x; }
static long sgs_mouse_y(void) { tkos_mouse_state_t m; sys_mouse_state(&m); return m.y; }
static long sgs_mouse_btn(unsigned long mask) {
    tkos_mouse_state_t m;
    sys_mouse_state(&m);
    return (m.buttons & mask) ? 1 : 0;
}
'''),
    ('clock', r'''#define SGS_HOUR 0
#define SGS_MIN 1
#define SGS_SEC 2
#define SGS_DAY 3
#define SGS_MONTH 4
#define SGS_YEAR 5
static unsigned long sgs_clock(int what) {
    tkos_rtc_t t;
    sys_get_rtc(&t);
    if (what == SGS_HOUR) return t.hour;
    if (what == SGS_MIN) return t.min;
    if (what == SGS_SEC) return t.sec;
    if (what == SGS_DAY) return t.day;
    if (what == SGS_MONTH) return t.month;
    return t.year;
}
'''),
    ('rand', r'''/* n verilirse 1..n, n==0 ise ham 32-bit rastgele sayi */
static unsigned long sgs_rand(unsigned long n) {
    unsigned long r = sys_rand();
    return n ? 1 + r % n : r;
}
'''),
    ('val', r'''/* val: bastaki sayiyi oku (harfte durur)   num: tum rakamlari topla */
static uint64_t sgs_val(const char *s) {
    uint64_t v = 0;
    int neg = 0;
    while (*s == ' ') s++;
    if (*s == '-') { neg = 1; s++; }
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {          /* 0xFF onaltilik */
        const char *q = s + 2;
        int any = 0, d;
        for (;; q++) {
            if (*q >= '0' && *q <= '9') d = *q - '0';
            else if (*q >= 'A' && *q <= 'F') d = *q - 'A' + 10;
            else if (*q >= 'a' && *q <= 'f') d = *q - 'a' + 10;
            else break;
            v = (v << 4) | (uint64_t)d;
            any = 1;
        }
        if (any) return neg ? (uint64_t)0 - v : v;
        v = 0;
    } else if (s[0] == '0' && (s[1] == 'b' || s[1] == 'B') && (s[2] == '0' || s[2] == '1')) {   /* 0b101 ikilik */
        const char *q = s + 2;
        while (*q == '0' || *q == '1') { v = (v << 1) | (uint64_t)(*q - '0'); q++; }
        return neg ? (uint64_t)0 - v : v;
    }
    while (*s >= '0' && *s <= '9') { v = v * 10 + (uint64_t)(*s - '0'); s++; }
    return neg ? (uint64_t)0 - v : v;
}
static uint64_t sgs_num(const char *s) {
    uint64_t v = 0;
    for (; *s; s++)
        if (*s >= '0' && *s <= '9') v = v * 10 + (uint64_t)(*s - '0');
    return v;
}
'''),
    ('readv', r'''/* klavyeden satir oku: Enter'a kadar, yansitarak; '\n' metne DAHIL (ELVES gibi) */
static void sgs_readv(char *dst, unsigned long cap, const char *prompt) {
    unsigned long n = 0;
    if (prompt) sys_write(prompt);
    for (;;) {
        char c;
#ifdef SGS_POLL
        while (!sgs_kbhit()) { SGS_YIELD(); }
#endif
        c = sgs_getc();
        if (c == '\n' || c == '\r') {
            sys_putc('\n');
            if (n < cap) dst[n++] = '\n';
            break;
        }
        if (c == '\b') {
            if (n > 0) { n--; sys_putc('\b'); }
            continue;
        }
        if (c >= 0x20 && c < 0x7F && n + 1 < cap) {
            dst[n++] = c;
            sys_putc(c);
        }
    }
    while (n <= cap) dst[n++] = 0;
}
'''),
    ('readv_num', r'''static uint64_t sgs_readv_num(const char *prompt) {
    char tmp[34];
    sgs_readv(tmp, 32, prompt);
    return sgs_val(tmp);
}
'''),
    ('strfn', r'''static void sgs_up_str(char *dst, unsigned long cap, const char *src) {
    unsigned long i = 0;
    while (i < cap && src[i]) {
        char c = src[i];
        dst[i] = (c >= 'a' && c <= 'z') ? (char)(c - 32) : c;
        i++;
    }
    while (i <= cap) dst[i++] = 0;
}
/* str: rakamlari atla (metin olmayanlari es gec) */
static void sgs_str_letters(char *dst, unsigned long cap, const char *src) {
    unsigned long i, j = 0;
    for (i = 0; src[i] && j < cap; i++)
        if (!(src[i] >= '0' && src[i] <= '9')) dst[j++] = src[i];
    while (j <= cap) dst[j++] = 0;
}
/* getchar: b. karakterden (1 tabanli) n karakter; n < 0 ise sona kadar */
static void sgs_getchar(char *dst, unsigned long cap, const char *src, long b, long n) {
    unsigned long len = sgs_slen(src), j = 0;
    long i = b - 1;
    if (i < 0) i = 0;
    while ((unsigned long)i < len && (n < 0 || (long)j < n) && j < cap) dst[j++] = src[i++];
    while (j <= cap) dst[j++] = 0;
}
static void sgs_left_str(char *dst, unsigned long cap, const char *src, long n) {
    unsigned long i = 0;
    while (src[i] && (long)i < n && i < cap) { dst[i] = src[i]; i++; }
    while (i <= cap) dst[i++] = 0;
}
static void sgs_right_str(char *dst, unsigned long cap, const char *src, long n) {
    unsigned long len = sgs_slen(src), j = 0;
    unsigned long i = (n >= (long)len) ? 0 : len - (unsigned long)(n < 0 ? 0 : n);
    while (src[i] && j < cap) dst[j++] = src[i++];
    while (j <= cap) dst[j++] = 0;
}
'''),
    ('type_str', r'''static void sgs_type_str_u(char *dst, unsigned long cap, uint64_t v) {
    char b[24];
    sgs_scopy(dst, cap, sgs_u2s(v, b));
}
static void sgs_type_str_i(char *dst, unsigned long cap, int64_t v) {
    char b[24];
    sgs_scopy(dst, cap, sgs_i2s(v, b));
}
'''),
    ('add_str', r'''static char sgs_tmp[1025];
/* right: a+b   left: b+a  (dst, a ya da b ile ayni dizi olabilir) */
static void sgs_add_str(char *dst, unsigned long cap, const char *a, const char *b, int right) {
    unsigned long n = 0;
    const char *first = right ? a : b;
    const char *second = right ? b : a;
    while (*first && n < 1024) sgs_tmp[n++] = *first++;
    while (*second && n < 1024) sgs_tmp[n++] = *second++;
    sgs_tmp[n] = 0;
    sgs_scopy(dst, cap, sgs_tmp);
}
'''),
    ('file', r'''/* ---- dosya katmani: open dosyayi belleğe alir, close diske yazar ---- */
#define SGS_FILE_CAP 16384
#define SGS_FM_A 0
#define SGS_FM_W 1
#define SGS_FM_R 2
typedef struct {
    char *buf;
    unsigned long len, pos;
    int mode, ok;
    unsigned long drive;
    char name[16];
    unsigned long no_idx, no_epoch;     /* PrntScr_NumOne: siradaki madde, son basim donemi */
    unsigned long no_pick;              /* PrntScr_NumOne(@f, n): istenen madde no (0 = siradaki) */
    int no_any;
} sgs_file_t;

static void sgs_fclose(sgs_file_t *f) {
    if (!f->buf) return;
    if (f->mode != SGS_FM_R && f->ok) sys_fwrite(f->drive, f->name, f->buf, f->len);
    sys_free(f->buf);
    f->buf = 0;
    f->len = f->pos = 0;
    f->ok = 0;
}
static void sgs_fopen(sgs_file_t *f, const char *name, int mode, unsigned long drive) {
    unsigned long i;
    long n;
    if (f->buf) sgs_fclose(f);
    f->len = f->pos = 0;
    f->mode = mode;
    f->drive = drive;
    f->ok = 0;
    f->no_idx = 0;
    f->no_pick = 0;
    f->no_any = 0;
    for (i = 0; i < 15 && name[i] && name[i] != '\n'; i++) f->name[i] = name[i];
    f->name[i] = 0;
    f->buf = (char *)sys_alloc(SGS_FILE_CAP + 1);
    if (!f->buf) return;
    if (mode == SGS_FM_A) { f->ok = 1; return; }     /* a: bos baslar, close'ta bastan yazilir */
    n = sys_fread(drive, f->name, f->buf, SGS_FILE_CAP);
    if (n >= 0) { f->len = (unsigned long)n; f->ok = 1; }
    else if (mode == SGS_FM_W) f->ok = 1;            /* w: yoksa olusturulacak */
}
static int sgs_fexists(sgs_file_t *f) { return f->buf && f->ok; }
static void sgs_fputs(sgs_file_t *f, const char *s) {
    if (!f->buf || f->mode == SGS_FM_R) return;
    while (*s && f->len < SGS_FILE_CAP) f->buf[f->len++] = *s++;
}
static void sgs_fputc(sgs_file_t *f, char c) {
    if (!f->buf || f->mode == SGS_FM_R) return;
    if (f->len < SGS_FILE_CAP) f->buf[f->len++] = c;
}
/* bir satir oku ('\n' dahil); dosya bitince bos metin */
static void sgs_freadline(sgs_file_t *f, char *dst, unsigned long cap) {
    unsigned long n = 0;
    if (f->buf && f->mode != SGS_FM_A) {
        while (f->pos < f->len && n < cap) {
            char c = f->buf[f->pos++];
            dst[n++] = c;
            if (c == '\n') break;
        }
    }
    while (n <= cap) dst[n++] = 0;
}
'''),
    ('file_putnum', r'''static void sgs_fputu(sgs_file_t *f, uint64_t v) { char b[24]; sgs_fputs(f, sgs_u2s(v, b)); }
static void sgs_fputi(sgs_file_t *f, int64_t v) { char b[24]; sgs_fputs(f, sgs_i2s(v, b)); }
'''),
    ('file_puthex', r'''static void sgs_fputx(sgs_file_t *f, uint64_t v) { char b[72]; sgs_fputs(f, sgs_u2base(v, b, 4)); }
static void sgs_fputb(sgs_file_t *f, uint64_t v) { char b[72]; sgs_fputs(f, sgs_u2base(v, b, 1)); }
'''),
    ('type_str_x', r'''static void sgs_type_str_x(char *dst, unsigned long cap, uint64_t v) {
    char b[72];
    sgs_scopy(dst, cap, sgs_u2base(v, b, 4));
}
static void sgs_type_str_b(char *dst, unsigned long cap, uint64_t v) {
    char b[72];
    sgs_scopy(dst, cap, sgs_u2base(v, b, 1));
}
'''),
    ('file_readnum', r'''static uint64_t sgs_freadnum(sgs_file_t *f) {
    char tmp[34];
    sgs_freadline(f, tmp, 32);
    return sgs_val(tmp);
}
'''),
    ('flt', r'''/* ---- FL (ondalikli sayi): IEEE-754 tek duyarlikli (32 bit), YAZILIM ile; FPU kullanilmaz ---- */
typedef uint32_t sgs_fl;
#define SGS_F_SIGN 0x80000000u
#define SGS_F_INF  0x7F800000u
#define SGS_F_NAN  0x7FC00000u
#define SGS_F_ONE  0x3F800000u
static uint32_t sgs_fjam(uint32_t m, int sh) {          /* saga kaydir; kaybolan bitler bit 0'a yapisir */
    if (sh <= 0) return m;
    if (sh >= 32) return m != 0;
    return (m >> sh) | ((m << (32 - sh)) != 0);
}
/* deger = (m / 2^30) * 2^e, m [2^30, 2^31) araliginda; alt 7 bit yuvarlama bitleri (en yakin, cift) */
static sgs_fl sgs_fpack(uint32_t sign, int e, uint32_t m) {
    int ex = e + 126;
    uint32_t rb;
    if ((unsigned)ex >= 0xFD) {
        if (ex < 0) { m = sgs_fjam(m, -ex); ex = 0; }
        else if (ex > 0xFD || m + 0x40 >= 0x80000000u) return (sign << 31) | SGS_F_INF;
    }
    rb = m & 0x7F;
    m = (m + 0x40) >> 7;
    if (rb == 0x40) m &= ~(uint32_t)1;
    if (m == 0) ex = 0;
    return (sign << 31) + ((uint32_t)ex << 23) + m;
}
/* sifir/inf/nan disi: deger = m * 2^(e-23), m'nin bit 23'u 1 */
static void sgs_funpack(sgs_fl x, uint32_t *m, int *e) {
    uint32_t f = x & 0x7FFFFFu;
    int E = (int)((x >> 23) & 0xFF);
    if (E == 0) {
        E = -126;
        while (!(f & 0x800000u)) { f <<= 1; E--; }
        *m = f; *e = E;
    } else {
        *m = f | 0x800000u; *e = E - 127;
    }
}
static sgs_fl sgs_fadd(sgs_fl a, sgs_fl b) {
    uint32_t aa = a & 0x7FFFFFFFu, ab = b & 0x7FFFFFFFu;
    uint32_t sa = a >> 31, sb = b >> 31, ma, mb, m, sign, t;
    int ea, eb, e, d;
    if (aa > SGS_F_INF || ab > SGS_F_INF) return SGS_F_NAN;
    if (aa == SGS_F_INF) return (ab == SGS_F_INF && sa != sb) ? SGS_F_NAN : a;
    if (ab == SGS_F_INF) return b;
    if (aa == 0) return ab == 0 ? ((sa & sb) ? SGS_F_SIGN : 0) : b;
    if (ab == 0) return a;
    sgs_funpack(a, &ma, &ea);
    sgs_funpack(b, &mb, &eb);
    ma <<= 7; mb <<= 7;
    if (ea < eb) {
        t = ma; ma = mb; mb = t;
        d = ea; ea = eb; eb = d;
        t = sa; sa = sb; sb = t;
    }
    mb = sgs_fjam(mb, ea - eb);
    e = ea;
    if (sa == sb) {
        m = ma + mb; sign = sa;
        if (m >= 0x80000000u) { m = sgs_fjam(m, 1); e++; }
    } else {
        if (ma >= mb) { m = ma - mb; sign = sa; } else { m = mb - ma; sign = sb; }
        if (m == 0) return 0;
        while (m < 0x40000000u) { m <<= 1; e--; }
    }
    return sgs_fpack(sign, e, m);
}
static sgs_fl sgs_fsub(sgs_fl a, sgs_fl b) { return sgs_fadd(a, b ^ SGS_F_SIGN); }
static sgs_fl sgs_fmul(sgs_fl a, sgs_fl b) {
    uint32_t aa = a & 0x7FFFFFFFu, ab = b & 0x7FFFFFFFu, sign = (a ^ b) >> 31, ma, mb, m;
    int ea, eb, e;
    uint64_t p;
    if (aa > SGS_F_INF || ab > SGS_F_INF) return SGS_F_NAN;
    if (aa == SGS_F_INF || ab == SGS_F_INF) {
        if (aa == 0 || ab == 0) return SGS_F_NAN;
        return (sign << 31) | SGS_F_INF;
    }
    if (aa == 0 || ab == 0) return sign << 31;
    sgs_funpack(a, &ma, &ea);
    sgs_funpack(b, &mb, &eb);
    p = (uint64_t)ma * mb;
    if (p >= ((uint64_t)1 << 47)) { m = (uint32_t)(p >> 17) | ((p & 0x1FFFF) != 0); e = ea + eb + 1; }
    else { m = (uint32_t)(p >> 16) | ((p & 0xFFFF) != 0); e = ea + eb; }
    return sgs_fpack(sign, e, m);
}
/* sifira bolme: IEEE gibi +-inf (0/0 = nan) */
static sgs_fl sgs_fdiv(sgs_fl a, sgs_fl b) {
    uint32_t aa = a & 0x7FFFFFFFu, ab = b & 0x7FFFFFFFu, sign = (a ^ b) >> 31, ma, mb, q, r, m;
    int ea, eb, e, i;
    if (aa > SGS_F_INF || ab > SGS_F_INF) return SGS_F_NAN;
    if (aa == SGS_F_INF) return ab == SGS_F_INF ? SGS_F_NAN : ((sign << 31) | SGS_F_INF);
    if (ab == SGS_F_INF) return sign << 31;
    if (ab == 0) return aa == 0 ? SGS_F_NAN : ((sign << 31) | SGS_F_INF);
    if (aa == 0) return sign << 31;
    sgs_funpack(a, &ma, &ea);
    sgs_funpack(b, &mb, &eb);
    q = 0; r = ma;
    for (i = 0; i < 32; i++) {
        q <<= 1;
        if (r >= mb) { r -= mb; q |= 1; }
        r <<= 1;
    }
    if (q >= 0x80000000u) { m = (q >> 1) | (q & 1) | (r != 0); e = ea - eb; }
    else { m = q | (r != 0); e = ea - eb - 1; }
    return sgs_fpack(sign, e, m);
}
/* -1 / 0 / 1; nan varsa 2 (sirasiz) */
static int sgs_fcmp(sgs_fl a, sgs_fl b) {
    if ((a & 0x7FFFFFFFu) > SGS_F_INF || (b & 0x7FFFFFFFu) > SGS_F_INF) return 2;
    if (((a | b) & 0x7FFFFFFFu) == 0) return 0;
    if ((a ^ b) & SGS_F_SIGN) return (a & SGS_F_SIGN) ? -1 : 1;
    if (a == b) return 0;
    return ((a < b) ^ (a >> 31)) ? -1 : 1;
}
static int sgs_feq(sgs_fl a, sgs_fl b) { return sgs_fcmp(a, b) == 0; }
static int sgs_fne(sgs_fl a, sgs_fl b) { return sgs_fcmp(a, b) != 0; }
static int sgs_flt(sgs_fl a, sgs_fl b) { return sgs_fcmp(a, b) == -1; }
static int sgs_fgt(sgs_fl a, sgs_fl b) { return sgs_fcmp(a, b) == 1; }
static int sgs_fle(sgs_fl a, sgs_fl b) { int c = sgs_fcmp(a, b); return c == -1 || c == 0; }
static int sgs_fge(sgs_fl a, sgs_fl b) { int c = sgs_fcmp(a, b); return c == 1 || c == 0; }
static sgs_fl sgs_u2f(uint64_t v) {
    int p = 63;
    uint32_t m;
    if (v == 0) return 0;
    while (!(v >> p)) p--;
    if (p > 30) {
        int sh = p - 30;
        m = (uint32_t)(v >> sh);
        if (v & (((uint64_t)1 << sh) - 1)) m |= 1;
    } else {
        m = (uint32_t)(v << (30 - p));
    }
    return sgs_fpack(0, p, m);
}
static sgs_fl sgs_i2f(int64_t v) {
    if (v < 0) return sgs_u2f((uint64_t)0 - (uint64_t)v) | SGS_F_SIGN;
    return sgs_u2f((uint64_t)v);
}
/* tamsayiya (sifira dogru kirpar; tasarsa sinira dayanir; nan = 0) */
static int64_t sgs_f2i(sgs_fl x) {
    uint32_t ax = x & 0x7FFFFFFFu, m;
    int e;
    uint64_t v;
    if (ax > SGS_F_INF) return 0;
    if (ax < SGS_F_ONE) return 0;
    sgs_funpack(x, &m, &e);
    if (ax >= SGS_F_INF || e >= 63)
        return (x >> 31) ? (int64_t)((uint64_t)1 << 63) : (int64_t)(((uint64_t)1 << 63) - 1);
    v = e >= 23 ? (uint64_t)m << (e - 23) : (uint64_t)m >> (23 - e);
    return (x >> 31) ? (int64_t)((uint64_t)0 - v) : (int64_t)v;
}
'''),
    ('flt_print', r'''/* FL -> yazi: en cok 6 ondalik basamak, sondaki sifirlar atilir ("12.5", "3", "0.001"); nan / inf / -inf.
 * out en az 64 bayt. Yazilan uzunlugu dondurur. */
static unsigned long sgs_ftoa(char *out, sgs_fl x) {
    char *o = out, b[24], *p;
    uint32_t ax = x & 0x7FFFFFFFu, m, q = 0;
    int e, neg = (int)(x >> 31), i;
    uint64_t ip;
    if (ax > SGS_F_INF) { o[0] = 'n'; o[1] = 'a'; o[2] = 'n'; o[3] = 0; return 3; }
    if (ax == SGS_F_INF) {
        if (neg) *o++ = '-';
        *o++ = 'i'; *o++ = 'n'; *o++ = 'f'; *o = 0;
        return (unsigned long)(o - out);
    }
    if (ax == 0) { o[0] = '0'; o[1] = 0; return 1; }
    sgs_funpack(x, &m, &e);
    if (e >= 63) {                           /* 2^63 ve ustu: tam deger, 128 bitlik sayi olarak */
        uint32_t limb[4], chunk[5], rem;
        int s = e - 23, w = s >> 5, bt = s & 31, nc = 0;
        limb[0] = limb[1] = limb[2] = limb[3] = 0;
        limb[w] |= m << bt;
        if (bt && w + 1 < 4) limb[w + 1] |= m >> (32 - bt);
        while (limb[0] | limb[1] | limb[2] | limb[3]) {
            uint64_t r64;
            rem = 0;
            for (i = 3; i >= 0; i--) {
                uint64_t cur = ((uint64_t)rem << 32) | limb[i];
                limb[i] = (uint32_t)sgs_udivmod64(cur, 1000000000u, &r64);
                rem = (uint32_t)r64;
            }
            chunk[nc++] = rem;
        }
        if (neg) *o++ = '-';
        for (i = nc - 1; i >= 0; i--) {
            p = sgs_u2s(chunk[i], b);
            if (i != nc - 1) { int pad = 9 - (int)sgs_slen(p); while (pad-- > 0) *o++ = '0'; }
            while (*p) *o++ = *p++;
        }
        *o = 0;
        return (unsigned long)(o - out);
    }
    if (e >= 23) {
        ip = (uint64_t)m << (e - 23);
    } else {
        int sh = 23 - e;
        if (sh >= 64) {
            ip = 0;
        } else {
            uint64_t mask = ((uint64_t)1 << sh) - 1, prod, half, rm, q64;
            ip = (uint64_t)m >> sh;
            prod = ((uint64_t)m & mask) * 1000000u;
            q64 = prod >> sh;
            rm = prod & mask;
            half = (uint64_t)1 << (sh - 1);
            if (rm > half || (rm == half && (q64 & 1))) q64++;
            q = (uint32_t)q64;
            if (q >= 1000000u) { q -= 1000000u; ip++; }
        }
    }
    if (neg && (ip != 0 || q != 0)) *o++ = '-';
    p = sgs_u2s(ip, b);
    while (*p) *o++ = *p++;
    if (q) {
        char d[6];
        int n = 6;
        for (i = 5; i >= 0; i--) { d[i] = (char)('0' + q % 10); q /= 10; }
        while (n > 0 && d[n - 1] == '0') n--;
        *o++ = '.';
        for (i = 0; i < n; i++) *o++ = d[i];
    }
    *o = 0;
    return (unsigned long)(o - out);
}
static void sgs_put_f(sgs_fl x) { char b[64]; sgs_ftoa(b, x); sys_write(b); }
'''),
    ('flt_parse', r'''/* yazi -> FL: bosluk, [+-], rakamlar, [.rakamlar], [e[+-]rakamlar]; sayi yoksa 0.
 * 7 haneye kadar olan sayilar tam yuvarlanir; daha uzunlari yaklasiktir. */
static sgs_fl sgs_fpow10(int n) {
    sgs_fl r = SGS_F_ONE;
    while (n > 0 && r != SGS_F_INF) {
        int st = n > 10 ? 10 : n, i;
        uint64_t k = 1;
        for (i = 0; i < st; i++) k *= 10;
        r = sgs_fmul(r, sgs_u2f(k));
        n -= st;
    }
    return r;
}
static sgs_fl sgs_fval(const char *s) {
    uint64_t mant = 0;
    int ex10 = 0, neg = 0, any = 0, ev = 0, eneg = 0;
    sgs_fl f;
    while (*s == ' ') s++;
    if (*s == '-') { neg = 1; s++; } else if (*s == '+') s++;
    while (*s >= '0' && *s <= '9') {
        any = 1;
        if (mant < (uint64_t)100000000000000000ULL) mant = mant * 10 + (uint64_t)(*s - '0'); else ex10++;
        s++;
    }
    if (*s == '.') {
        s++;
        while (*s >= '0' && *s <= '9') {
            any = 1;
            if (mant < (uint64_t)100000000000000000ULL) { mant = mant * 10 + (uint64_t)(*s - '0'); ex10--; }
            s++;
        }
    }
    if (!any) return 0;
    if (*s == 'e' || *s == 'E') {
        const char *q = s + 1;
        if (*q == '-') { eneg = 1; q++; } else if (*q == '+') q++;
        if (*q >= '0' && *q <= '9') {
            while (*q >= '0' && *q <= '9') { if (ev < 1000) ev = ev * 10 + (*q - '0'); q++; }
            ex10 += eneg ? -ev : ev;
        }
    }
    if (mant == 0) return neg ? SGS_F_SIGN : 0;
    f = sgs_u2f(mant);
    if (ex10 > 0) f = sgs_fmul(f, sgs_fpow10(ex10 > 400 ? 400 : ex10));
    else if (ex10 < 0) f = sgs_fdiv(f, sgs_fpow10(-ex10 > 400 ? 400 : -ex10));
    return neg ? (f | SGS_F_SIGN) : f;
}
'''),
    ('file_putf', r'''static void sgs_fputf(sgs_file_t *f, sgs_fl x) { char b[64]; sgs_ftoa(b, x); sgs_fputs(f, b); }
'''),
    ('file_readf', r'''static sgs_fl sgs_freadf(sgs_file_t *f) {
    char tmp[34];
    sgs_freadline(f, tmp, 32);
    return sgs_fval(tmp);
}
'''),
    ('readv_f', r'''static sgs_fl sgs_readv_f(const char *prompt) {
    char tmp[34];
    sgs_readv(tmp, 32, prompt);
    return sgs_fval(tmp);
}
'''),
    ('type_str_f', r'''static void sgs_type_str_f(char *dst, unsigned long cap, sgs_fl x) {
    char b[64];
    sgs_ftoa(b, x);
    sgs_scopy(dst, cap, b);
}
'''),
    ('scrprnt', r'''/* ekrandaki yaziyi (banner/kayan yazi haric) acik dosyaya ekle */
static void sgs_scrprnt(sgs_file_t *f, unsigned long first_row) {
    if (!f->buf || f->mode == SGS_FM_R || f->len >= SGS_FILE_CAP) return;
    if (sgs_win_ok) {       /* LEFT/RIGHT penceresi: tum ekrani al, yalnizca pencerenin satir/sutunlarini yaz */
        char *tmp = (char *)sys_alloc(32768);
        unsigned long n, i = 0, row = 0;
        if (!tmp) return;
        n = sys_scr_text(tmp, 32767, 0);
        while (i < n && row < sgs_win.row0 + sgs_win.rows) {
            unsigned long st = i, len, a, b, e;
            while (i < n && tmp[i] != '\n') i++;
            len = i - st;
            if (i < n) i++;
            if (row >= sgs_win.row0) {
                a = sgs_win.col0 < len ? sgs_win.col0 : len;
                b = sgs_win.col0 + sgs_win.cols < len ? sgs_win.col0 + sgs_win.cols : len;
                e = b;
                while (e > a && tmp[st + e - 1] == ' ') e--;
                while (a < e && f->len < SGS_FILE_CAP) f->buf[f->len++] = tmp[st + a++];
                if (f->len < SGS_FILE_CAP) f->buf[f->len++] = '\n';
            }
            row++;
        }
        sys_free(tmp);
        return;
    }
    f->len += sys_scr_text(f->buf + f->len, SGS_FILE_CAP - f->len, first_row);
}
'''),
    ('prlay', r'''/* ---- ortak satir yerlesimi: metin KELIME bazinda sarmalanip satirlara ayrilir ----
 * Kaydirmali PrntScr ve PrntScr_NumOne kullanir. Girinti korunur (tab = 4); yalnizca satira sigmayacak
 * kadar uzun tek bir kelime bolunur. Satirlar txt icinde '\0' ile ayrilir, ls[] baslangic ofsetleridir. */
#ifndef SGS_PR_MAX
#define SGS_PR_MAX 200                 /* en cok sutun */
#endif
typedef struct { char *txt; unsigned long *ls; unsigned long n, wlen, cap, maxl; } sgs_lay_t;
static void sgs_lay_free(sgs_lay_t *L) {
    if (L->txt) { sys_free(L->txt); L->txt = 0; }
    if (L->ls) { sys_free(L->ls); L->ls = 0; }
    L->n = 0;
}
static void sgs_lay_add(sgs_lay_t *L, const char *p, unsigned long len) {
    unsigned long k;
    if (L->n >= L->maxl || L->wlen + len + 1 > L->cap) return;
    L->ls[L->n++] = L->wlen;
    for (k = 0; k < len; k++) L->txt[L->wlen++] = p[k];
    L->txt[L->wlen++] = 0;
}
static const char *sgs_lay_line(const sgs_lay_t *L, unsigned long i) { return L->txt + L->ls[i]; }
static void sgs_lay_run(sgs_lay_t *L, const char *s, unsigned long n, unsigned long cols) {
    char ln[SGS_PR_MAX + 2];
    unsigned long i = 0, pend = 0, ll = 0, wl, k;
    while (i < n && L->n < L->maxl) {
        unsigned char ch = (unsigned char)s[i];
        if (ch == '\r') { i++; continue; }
        if (ch == '\n') { sgs_lay_add(L, ln, ll); ll = 0; pend = 0; i++; continue; }
        if (ch == ' ' || ch == '\t') { pend += (ch == '\t') ? 4 : 1; i++; continue; }
        wl = 0;
        while (i + wl < n && (unsigned char)s[i + wl] > ' ') wl++;
        if (ll > 0 && ll + pend + wl > cols && wl <= cols) {   /* kelime sigmiyor: alta gec */
            sgs_lay_add(L, ln, ll);
            ll = 0; pend = 0;
        }
        if (ll == 0 && wl <= cols && pend + wl > cols) pend = cols - wl;
        while (pend > 0 && ll < cols) { ln[ll++] = ' '; pend--; }
        pend = 0;
        for (k = 0; k < wl; k++) {                  /* cok uzun kelime zorunlu bolunur */
            if (ll >= cols) { sgs_lay_add(L, ln, ll); ll = 0; }
            ln[ll++] = s[i + k];
        }
        i += wl;
    }
    if (ll > 0) sgs_lay_add(L, ln, ll);
}
/* 1: tamam; 0: bellek yok. cols en cok SGS_PR_MAX olmali */
static int sgs_lay_make(sgs_lay_t *L, const char *s, unsigned long n, unsigned long cols, unsigned long maxl) {
    L->txt = 0; L->ls = 0; L->n = 0; L->wlen = 0; L->maxl = maxl;
    L->cap = 4 * n + maxl + 8;
    L->txt = (char *)sys_alloc(L->cap);
    L->ls = (unsigned long *)sys_alloc((maxl + 1) * sizeof(unsigned long));
    if (!L->txt || !L->ls) { sgs_lay_free(L); return 0; }
    sgs_lay_run(L, s, n, cols);
    return 1;
}
'''),
    ('prview', r'''/* ---- PrntScr kaydirmali goruntuleyici (yalnizca LEFT/RIGHT penceresi) ----
 * Metin sgs_lay_* ile pencerenin sutun sayisina sarmalanir. Pencereye sigarsa dogrudan yazilir.
 * Sigmazsa ilk sayfa gosterilir, son satir durum cubugu olur ve program DURMADAN devam eder:
 * kaydirma tuslari SGS_YIELD() / bekleme / tus okuma sirasinda islenir (sgs_view_poll). Baska tuslar
 * programa aynen gecer (bkz. sgs_pk). Kapatmak: PrntScrOff(), clear() ya da yeni PrntScr.
 * Metin en cok 65536 bayt, 4096 satirdir. */
#define SGS_PV_MAXL 4096
#define SGS_PV_MAXTXT 65536
static sgs_lay_t sgs_pv_L;
static unsigned long sgs_pv_top;
static unsigned long sgs_pv_c0, sgs_pv_r0, sgs_pv_cols, sgs_pv_vis;
static int sgs_pv_bar;
static void sgs_pv_off(void) {
    sgs_lay_free(&sgs_pv_L);
    sgs_pv_on = 0;
}
static unsigned long sgs_pv_cat(char *d, unsigned long n, unsigned long cap, const char *s) {
    while (*s && n < cap) d[n++] = *s++;
    return n;
}
static void sgs_pv_draw(void) {
    char row[SGS_PR_MAX + 2], nb[24];
    unsigned long i, k, len, idx, n;
    for (i = 0; i < sgs_pv_vis; i++) {
        idx = sgs_pv_top + i;
        len = 0;
        if (idx < sgs_pv_L.n) {
            const char *p = sgs_lay_line(&sgs_pv_L, idx);
            while (p[len] && len < sgs_pv_cols) { row[len] = p[len]; len++; }
        }
        for (k = len; k < sgs_pv_cols; k++) row[k] = ' ';
        row[sgs_pv_cols] = 0;
        sys_con_print_at(sgs_pv_c0, sgs_pv_r0 + i, row, sgs_fg, sgs_bg);
    }
    if (!sgs_pv_bar) return;
    n = 0;
    n = sgs_pv_cat(row, n, sgs_pv_cols, " ");
    n = sgs_pv_cat(row, n, sgs_pv_cols, sgs_u2s(sgs_pv_top + 1, nb));
    n = sgs_pv_cat(row, n, sgs_pv_cols, "-");
    k = sgs_pv_top + sgs_pv_vis;
    if (k > sgs_pv_L.n) k = sgs_pv_L.n;
    n = sgs_pv_cat(row, n, sgs_pv_cols, sgs_u2s(k, nb));
    n = sgs_pv_cat(row, n, sgs_pv_cols, "/");
    n = sgs_pv_cat(row, n, sgs_pv_cols, sgs_u2s(sgs_pv_L.n, nb));
    n = sgs_pv_cat(row, n, sgs_pv_cols, "  UP DN PGUP PGDN HOME END");
    while (n < sgs_pv_cols) row[n++] = ' ';
    row[sgs_pv_cols] = 0;
    sys_con_print_at(sgs_pv_c0, sgs_pv_r0 + sgs_pv_vis, row, 15, 9);
}
static void sgs_pv_scroll_to(long t) {
    long mx = (sgs_pv_L.n > sgs_pv_vis) ? (long)(sgs_pv_L.n - sgs_pv_vis) : 0;
    if (t < 0) t = 0;
    if (t > mx) t = mx;
    if ((unsigned long)t == sgs_pv_top) return;
    sgs_pv_top = (unsigned long)t;
    sgs_pv_draw();
}
/* 1: kaydirma tusuydu ve islendi; 0: baska tus (programa aittir) */
static int sgs_pv_scroll_key(char c) {
    unsigned char k = (unsigned char)c;
    long t = (long)sgs_pv_top;
    long pg = (sgs_pv_vis > 1) ? (long)sgs_pv_vis - 1 : 1;
    if (k == SGS_KEY_UP) t--;
    else if (k == SGS_KEY_DOWN) t++;
    else if (k == SGS_KEY_PGUP) t -= pg;
    else if (k == SGS_KEY_PGDN) t += pg;
    else if (k == SGS_KEY_HOME) t = 0;
    else if (k == SGS_KEY_END) t = (long)sgs_pv_L.n;
    else return 0;
    sgs_pv_scroll_to(t);
    return 1;
}
/* 1: metin ele alindi; 0: bellek yok (cagiran eski yontemle yazar) */
static int sgs_pv_show(const char *s, unsigned long n) {
    unsigned long c = 0, r = 0, top, h, cols, cr;
    if (n > SGS_PV_MAXTXT) n = SGS_PV_MAXTXT;
    sgs_pv_off();
    cols = sgs_win.cols;
    if (cols > SGS_PR_MAX) cols = SGS_PR_MAX;
    if (cols == 0 || sgs_win.rows == 0) return 0;
    sys_con_getcursor(&c, &r);
    if (c < sgs_win.col0 || c >= sgs_win.col0 + sgs_win.cols ||
        r < sgs_win.row0 || r >= sgs_win.row0 + sgs_win.rows) { c = sgs_win.col0; r = sgs_win.row0; }
    top = (r - sgs_win.row0) + ((c > sgs_win.col0) ? 1 : 0);
    if (top >= sgs_win.rows) top = 0;
    h = sgs_win.rows - top;
    if (!sgs_lay_make(&sgs_pv_L, s, n, cols, SGS_PV_MAXL)) return 0;
    sgs_pv_c0 = sgs_win.col0;
    sgs_pv_cols = cols;
    sgs_pv_r0 = sgs_win.row0 + top;
    sgs_pv_top = 0;
    if (sgs_pv_L.n <= h) {               /* pencereye sigiyor: yaz, goruntuleyici gerekmez */
        sgs_pv_bar = 0;
        sgs_pv_vis = sgs_pv_L.n;
        if (sgs_pv_L.n) sgs_pv_draw();
        cr = sgs_pv_r0 + sgs_pv_L.n;
        if (cr >= sgs_win.row0 + sgs_win.rows) cr = sgs_win.row0 + sgs_win.rows - 1;
        sys_con_setcursor(sgs_win.col0, cr);
        sgs_pv_off();
        return 1;
    }
    sgs_pv_bar = (h >= 2);
    sgs_pv_vis = sgs_pv_bar ? h - 1 : h;
    sgs_pv_on = 1;
    sgs_pv_draw();
    sys_con_setcursor(sgs_win.col0, sgs_pv_r0 + sgs_pv_vis);     /* imlec durum cubugu satirinda */
    return 1;
}
'''),
    ('prntscr', r'''/* PrntScr: metni KELIME bazinda sarmalayarak yazar (kelime bolunmez; yalnizca satira sigmayacak
 * kadar uzun tek bir kelime bolunur). LEFT/RIGHT penceresinde pencerenin disina ASLA yazmaz;
 * pencere dolunca yazma durur. Diger kiplerde konsol (kabuk penceresi / tam ekran) kendisi kayar. */
#define SGS_PR_MAX 200
static unsigned long sgs_pr_c0, sgs_pr_r0, sgs_pr_cols, sgs_pr_rows;
static unsigned long sgs_pr_row, sgs_pr_col0, sgs_pr_len;
static int sgs_pr_stop;
static char sgs_pr_line[SGS_PR_MAX + 2];
static void sgs_pr_flush(int newline) {
    sgs_pr_line[sgs_pr_len] = 0;
    if (sgs_win_ok) {
        if (sgs_pr_len) {
            sys_con_print_at(sgs_pr_c0 + sgs_pr_col0, sgs_pr_r0 + sgs_pr_row, sgs_pr_line, sgs_fg, sgs_bg);
            sgs_pr_col0 += sgs_pr_len;
        }
        if (newline) {
            sgs_pr_row++;
            sgs_pr_col0 = 0;
            if (sgs_pr_row >= sgs_pr_rows) sgs_pr_stop = 1;
        }
    } else {
        if (sgs_pr_len) {
            unsigned long c = 0, r = 0;
            sys_write(sgs_pr_line);
            sgs_pr_col0 += sgs_pr_len;
            if (newline) {
                sys_con_getcursor(&c, &r);
                if (c != 0) sys_putc('\n');       /* satir tam dolduysa konsol zaten alta gecmistir */
            }
        } else if (newline) {
            sys_putc('\n');
        }
        if (newline) sgs_pr_col0 = 0;
    }
    sgs_pr_len = 0;
}
static void sgs_pr_text(const char *s, unsigned long n) {
    unsigned long i = 0, pend = 0, wl, k, c = 0, r = 0;
#ifdef SGS_VIEW
    if (sgs_win_ok && sgs_pv_show(s, n)) return;     /* pencere: kaydirmali goruntuleyici */
#endif
    sgs_pr_stop = 0;
    sgs_pr_len = 0;
    sys_con_getcursor(&c, &r);
    if (sgs_win_ok) {
        sgs_pr_c0 = sgs_win.col0; sgs_pr_r0 = sgs_win.row0;
        sgs_pr_cols = sgs_win.cols; sgs_pr_rows = sgs_win.rows;
        if (c < sgs_pr_c0 || c >= sgs_pr_c0 + sgs_pr_cols || r < sgs_pr_r0 || r >= sgs_pr_r0 + sgs_pr_rows) {
            c = sgs_pr_c0; r = sgs_pr_r0;
        }
        sgs_pr_col0 = c - sgs_pr_c0;
        sgs_pr_row = r - sgs_pr_r0;
    } else {
        unsigned long vr = 0;
        sys_con_vp_size(&sgs_pr_cols, &vr);
        sgs_pr_c0 = 0; sgs_pr_r0 = 0; sgs_pr_rows = 0;
        sgs_pr_col0 = c;
        sgs_pr_row = 0;
    }
    if (sgs_pr_cols > SGS_PR_MAX) sgs_pr_cols = SGS_PR_MAX;
    if (sgs_pr_cols == 0 || sgs_pr_col0 >= sgs_pr_cols) sgs_pr_col0 = 0;
    while (i < n && !sgs_pr_stop) {
        unsigned char ch = (unsigned char)s[i];
        if (ch == '\r') { i++; continue; }
        if (ch == '\n') { sgs_pr_flush(1); pend = 0; i++; continue; }
        if (ch == ' ' || ch == '\t') { pend += (ch == '\t') ? 4 : 1; i++; continue; }
        wl = 0;
        while (i + wl < n && (unsigned char)s[i + wl] > ' ') wl++;
        if (sgs_pr_col0 + sgs_pr_len + pend + wl > sgs_pr_cols && wl <= sgs_pr_cols &&
            (sgs_pr_len > 0 || sgs_pr_col0 > 0)) {       /* kelime sigmiyor: alta gec, bastaki bosluklar atilir */
            sgs_pr_flush(1);
            pend = 0;
            if (sgs_pr_stop) break;
        }
        if (sgs_pr_len == 0 && sgs_pr_col0 == 0 && wl <= sgs_pr_cols && pend + wl > sgs_pr_cols)
            pend = sgs_pr_cols - wl;                   /* girinti kelimeyi bolmesin diye kisalir */
        while (pend > 0 && sgs_pr_col0 + sgs_pr_len < sgs_pr_cols) { sgs_pr_line[sgs_pr_len++] = ' '; pend--; }
        pend = 0;
        for (k = 0; k < wl && !sgs_pr_stop; k++) {      /* sigan kelime tek parca; cok uzunsa zorunlu bolunur */
            if (sgs_pr_col0 + sgs_pr_len >= sgs_pr_cols) {
                sgs_pr_flush(1);
                if (sgs_pr_stop) break;
            }
            sgs_pr_line[sgs_pr_len++] = s[i + k];
        }
        i += wl;
    }
    sgs_pr_flush(0);
    if (sgs_win_ok) {       /* imleci yazinin sonuna koy (pencere icinde kalacak sekilde) */
        unsigned long rr = sgs_pr_row, cc = sgs_pr_col0;
        if (cc >= sgs_pr_cols) { cc = 0; rr++; }
        if (rr >= sgs_pr_rows) { rr = sgs_pr_rows - 1; cc = 0; }
        sys_con_setcursor(sgs_pr_c0 + cc, sgs_pr_r0 + rr);
    }
}
static void sgs_prntscr_file(sgs_file_t *f) {
    if (!f->buf) return;
    sgs_pr_text(f->buf, f->len);
}
/* diskteki dosyanin tamamini (en cok 256 KB) yazar */
static void sgs_prntscr_disk(unsigned long drive, const char *name) {
    long sz = sys_fsize(drive, name);
    char *buf;
    long n;
    if (sz < 0) return;
    if (sz > 262144) sz = 262144;
    buf = (char *)sys_alloc((unsigned long)sz + 1);
    if (!buf) return;
    n = sys_fread(drive, name, buf, (unsigned long)sz);
    if (n > 0) sgs_pr_text(buf, (unsigned long)n);
    sys_free(buf);
}
'''),
    ('numone', r'''/* ---- PrntScr_NumOne(@dosya): numarali maddeleri (satir basinda "12." ya da "12.Metin") sirayla basar ----
 * Her cagri bir SONRAKI maddeyi basar: numarali satir + sonraki numarali satira kadar olan numarasiz
 * (devam) satirlar. Maddeler arasinda bir bos satir birakilir; madde ici satirlar bitisik gelir.
 * Numara tespiti, kelime sarmalama SONRASI olusan satirlar uzerinde yapilir ("3.14" gibi ondalik
 * sayilar numara sayilmaz). Sayac her dosya (@..) icin ayridir; open ile sifirlanir. Uygun satir
 * yoksa ya da maddeler bittiyse hicbir sey yazilmaz. */
static int sgs_no_isnum(const char *l) {
    unsigned long i = 0;
    while (l[i] >= '0' && l[i] <= '9') i++;
    return i > 0 && l[i] == '.' && !(l[i + 1] >= '0' && l[i + 1] <= '9');
}
/* pencere satirini sutun sayisina boslukla doldurarak yaz (eski yazi kalmasin) */
static void sgs_no_row(unsigned long col0, unsigned long r, const char *ln, unsigned long cols) {
    char row[SGS_PR_MAX + 2];
    unsigned long k = 0;
    while (ln[k] && k < cols) { row[k] = ln[k]; k++; }
    while (k < cols) row[k++] = ' ';
    row[cols] = 0;
    sys_con_print_at(col0, r, row, sgs_fg, sgs_bg);
}
static void sgs_prnumone(sgs_file_t *f) {
    sgs_lay_t L;
    unsigned long cols = 0, rows = 0, c = 0, r = 0, i, a = 0, b, seen = 0, done = 0;
    int found = 0, blank;
    if (!f->buf) return;
    if (sgs_win_ok) cols = sgs_win.cols; else sys_con_vp_size(&cols, &rows);
    if (cols > SGS_PR_MAX) cols = SGS_PR_MAX;
    if (cols == 0) return;
    if (!sgs_lay_make(&L, f->buf, f->len, cols, 4096)) { f->no_pick = 0; return; }
    if (f->no_pick) {                       /* n. madde: toplam madde sayisina gore basa sarar */
        unsigned long tot = 0;
        for (i = 0; i < L.n; i++) if (sgs_no_isnum(sgs_lay_line(&L, i))) tot++;
        if (tot) f->no_idx = (f->no_pick - 1) % tot;
        f->no_pick = 0;
    }
    for (i = 0; i < L.n; i++) {
        if (sgs_no_isnum(sgs_lay_line(&L, i))) {
            if (seen == f->no_idx) { a = i; found = 1; break; }
            seen++;
        }
    }
    if (!found) { sgs_lay_free(&L); return; }
    b = a + 1;
    while (b < L.n && !sgs_no_isnum(sgs_lay_line(&L, b))) b++;
    while (b > a + 1 && sgs_lay_line(&L, b - 1)[0] == 0) b--;      /* sondaki bos satirlar maddeye dahil degil */
    blank = f->no_any && f->no_epoch == sgs_clr_epoch;            /* clear()'dan sonra ilk madde bosluksuz */
    sys_con_getcursor(&c, &r);
    if (sgs_win_ok) {
        unsigned long end = sgs_win.row0 + sgs_win.rows;
        if (c < sgs_win.col0 || c >= sgs_win.col0 + sgs_win.cols || r < sgs_win.row0 || r >= end) {
            c = sgs_win.col0; r = sgs_win.row0;
        }
        if (c > sgs_win.col0) r++;                                 /* satir ortasindaysa alt satirdan basla */
        if (blank && r < end) { sgs_no_row(sgs_win.col0, r, "", cols); r++; }
        else if (blank) r++;
        for (i = a; i < b && r < end; i++, r++) {
            sgs_no_row(sgs_win.col0, r, sgs_lay_line(&L, i), cols);
            done++;
        }
        if (done) sys_con_setcursor(sgs_win.col0, r < end ? r : end - 1);
    } else {
        if (c != 0) sys_putc('\n');
        if (blank) sys_putc('\n');
        for (i = a; i < b; i++) {
            const char *ln = sgs_lay_line(&L, i);
            if (!ln[0]) { sys_putc('\n'); done++; continue; }
            sys_write(ln);
            sys_con_getcursor(&c, &r);
            if (c != 0) sys_putc('\n');                            /* tam dolan satirda konsol zaten alta gecer */
            done++;
        }
    }
    if (done) { f->no_idx++; f->no_any = 1; f->no_epoch = sgs_clr_epoch; }   /* sigmadiysa madde tuketilmez */
    sgs_lay_free(&L);
}
static void sgs_prnumone_at(sgs_file_t *f, unsigned long n) {
    if (!f->buf) return;
    f->no_pick = n ? n : 1;
    sgs_prnumone(f);
}
'''),
    ('bantitle', r'''/* app(#s baslik): "PROGRAM - BASLIK" (buyuk harf, en cok 63 karakter) */
static void sgs_ban_title(char *dst, const char *name) {
    const char *pre = "PROGRAM - ";
    unsigned long n = 0, i = 0;
    while (pre[n]) { dst[n] = pre[n]; n++; }
    while (name[i] && n < 63) {
        char ch = name[i++];
        if (ch >= 'a' && ch <= 'z') ch = (char)(ch - 32);
        dst[n++] = ch;
    }
    dst[n] = 0;
}
'''),
    ('colname', r'''/* app(..., #s renk): renk adi -> 0-@@NPAL@@ (buyuk/kucuk harf fark etmez); bilinmiyorsa -1 */
static const char *const sgs_col_names[@@NPAL@@] = { @@COLNAMES@@ };
static int sgs_color_by_name(const char *s) {
    int k;
    for (k = 0; k < @@NPAL@@; k++) {
        const char *a = s, *b = sgs_col_names[k];
        while (*a && *b) {
            char x = *a, y = *b;
            if (x >= 'a' && x <= 'z') x = (char)(x - 32);
            if (x != y) break;
            a++; b++;
        }
        if (!*a && !*b) return k;
    }
    return -1;
}
'''),
    ('quit', ''),
]

RUNTIME_DEPS = {
    'sounds': ('wait',),
    'scrprnt': ('file',),
    'prntscr': ('file', 'color'),
    'prview': ('color', 'u2s', 'prlay'),
    'numone': ('file', 'color', 'prlay'),
    'button': ('scmp',),
    'data': ('scmp',),
    'fsize_str': ('scopy', 'u2s'),
    'u2s': ('div64',),
    'put_num': ('u2s',),
    'readv_num': ('readv', 'val'),
    'strfn': ('slen',),
    'type_str': ('scopy', 'u2s'),
    'add_str': ('scopy',),
    'file_putnum': ('file', 'u2s'),
    'file_readnum': ('file', 'val'),
    'flt_print': ('flt', 'u2s', 'slen'),
    'flt_parse': ('flt',),
    'file_putf': ('flt_print', 'file'),
    'file_readf': ('flt_parse', 'file'),
    'readv_f': ('flt_parse', 'readv'),
    'type_str_f': ('flt_print', 'scopy'),
    'put_hex': ('u2x',),
    'file_puthex': ('file', 'u2x'),
    'type_str_x': ('scopy', 'u2x'),
}


# ===========================================================================
# 5) KOMUT SATIRI
# ===========================================================================

def lex_included(src, fidx):
    try:
        toks = lex(src)
    except SgsError as e:
        raise SgsError(e.msg, e.line + fidx * FILE_LINE)
    for t in toks:
        t.line += fidx * FILE_LINE
    return toks


def expand_includes(toks, base_file, seen, depth=0):
    """INCLUDE "dosya.sgs" [;]  ->  dosyanin jetonlari o yere eklenir (her dosya bir kez)"""
    out = []
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        if t.kind == 'id' and t.val == 'INCLUDE':
            nt = toks[i + 1] if i + 1 < n else None
            if nt is None or nt.kind != 'str':
                raise SgsError('INCLUDE "dosya.sgs" biciminde yazin', t.line)
            name = nt.val.decode('latin-1')
            i += 2
            if i < n and toks[i].kind == 'op' and toks[i].val == ';':
                i += 1
            if depth >= 16:
                raise SgsError('INCLUDE cok ic ice (dongu olabilir)', t.line)
            cands = [os.path.join(os.path.dirname(os.path.abspath(base_file)), name), name]
            path = None
            for c in cands:
                if os.path.isfile(c):
                    path = os.path.abspath(c)
                    break
            if path is None:
                raise SgsError('INCLUDE: "%s" dosyasi bulunamadi (programin bulundugu klasore bakildi)' % name, t.line)
            if path in seen:
                continue
            seen.add(path)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    src = f.read()
            except (IOError, OSError) as e:
                raise SgsError('INCLUDE: "%s" okunamadi: %s' % (name, e), t.line)
            fidx = len(SRC_FILES)
            SRC_FILES.append((name, src.split('\n')))
            sub = lex_included(src, fidx)[:-1]       # eof atilir
            out.extend(expand_includes(sub, path, seen, depth + 1))
            continue
        out.append(t)
        i += 1
    return out


def translate(src_text, fname, comments=True):
    del SRC_FILES[:]
    SRC_FILES.append((fname, src_text.split('\n')))
    toks = lex(src_text)
    seen = set([os.path.abspath(fname)])
    toks = expand_includes(toks, fname, seen)
    items = Parser(toks).parse_program()
    comp = Compiler(items, src_text.split('\n'), fname, comments)
    return comp.compile()


def main(argv):
    inp = None
    out = None
    comments = True
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in ('-h', '--help'):
            print(__doc__)
            return 0
        if a == '-o':
            i += 1
            if i >= len(argv):
                print('-o den sonra dosya adi gerekli', file=sys.stderr)
                return 2
            out = argv[i]
        elif a == '--no-comments':
            comments = False
        elif a.startswith('--scroll-keys='):
            parts = a.split('=', 1)[1].split(',')
            try:
                vals = [int(p, 0) for p in parts]
            except ValueError:
                print('--scroll-keys: sayilar (0x.. ya da ondalik) bekleniyordu', file=sys.stderr)
                return 2
            if len(vals) != 6 or len(set(vals)) != 6 or any(v < 1 or v > 255 or 32 <= v < 127 or v in (8, 10, 13, 27)
                                                            for v in vals):
                print('--scroll-keys=up,down,pgup,pgdn,home,end : 6 farkli kod (1-255; yazilabilir '
                      'karakter, Enter, Backspace, ESC olamaz)', file=sys.stderr)
                return 2
            for nm, v in zip(VIEW_KEY_NAMES, vals):
                VIEW_KEYS[nm] = v
        elif a.startswith('-'):
            print('bilinmeyen secenek: %s' % a, file=sys.stderr)
            return 2
        else:
            inp = a
        i += 1
    if inp is None:
        print('kullanim: python3 sgsc.py prog.sgs [-o prog.c] [--no-comments]', file=sys.stderr)
        return 2
    if out is None:
        base, ext = os.path.splitext(inp)
        out = base + '.c'
    try:
        with open(inp, 'r', encoding='utf-8') as f:
            src = f.read()
    except (IOError, OSError) as e:
        print('dosya acilamadi: %s' % e, file=sys.stderr)
        return 1
    try:
        c_code = translate(src, inp, comments)
    except SgsError as e:
        fn_, ln_ = locate(e.line)
        print('%s:%d: HATA: %s' % (inp if fn_ == inp else fn_, ln_, e.msg), file=sys.stderr)
        return 1
    with open(out, 'w', encoding='utf-8') as f:
        f.write(c_code)
    for n in NOTES:
        print('not: ' + n, file=sys.stderr)
    print('OK: %s -> %s' % (inp, out))
    print('simdi: ./build_tkx.sh %s %s' % (out, os.path.splitext(os.path.basename(inp))[0].upper() + '.TKX'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
