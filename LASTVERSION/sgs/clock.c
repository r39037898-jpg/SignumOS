/*
 * clock.c
 * SignumScript cevirici (sgsc.py) tarafindan clock.sgs dosyasindan uretildi.
 * Elle degistirmeyin: .sgs dosyasini duzenleyip yeniden cevirin.
 */
#include "tkx_abi.h"

#define sgs_kbhit() sys_kbhit()
#define sgs_getc() sys_getc()
#define SGS_YIELD() sys_yield()

#define SGS_BANNER_H 8
#define SGS_BANNER_COL 10
#define SGS_BANNER_FG 15

/* ---------------- calisma zamani (runtime) yardimcilari ---------------- */
/* 32-bit derlemede libgcc yok: 64-bit bolmeyi kendimiz yapiyoruz */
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

/* sayiyi yaziya cevir; buf en az 24 bayt; donen isaretci buf icinde */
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

static void sgs_put_u(uint64_t v) { char b[24]; sys_write(sgs_u2s(v, b)); }
static void sgs_put_i(int64_t v) { char b[24]; sys_write(sgs_i2s(v, b)); }

static unsigned long sgs_bg = 15;   /* o anki zemin rengi */
static unsigned long sgs_fg = 0;    /* o anki yazi rengi */
static void sgs_color(unsigned long fg, unsigned long bg) {
    sgs_bg = bg;
    sgs_fg = fg;
    sys_con_setcolor(fg, bg);
}

/* tus varsa oku, yoksa 0 don (beklemez) */
static char sgs_key_get(void) {
    return sgs_kbhit() ? sgs_getc() : 0;
}

#define SGS_HOUR 0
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

static int sgs_mid = -1;   /* marquee numarasi */

/* programi bitir: temizlik + sys_exit */
static void sgs_quit(void) {
    sys_kbcursor(0);
    if (sgs_mid >= 0) sys_marquee_destroy(sgs_mid);
    sys_kbd_unfocus();
    sys_hud_show();
    sys_exit(0);
}

/* ---------------- degiskenler (hepsi global) ---------------- */
static uint32_t CLCK_HOUR;
static uint32_t CLCK_MIN;
static uint32_t CLCK_SEC;
static uint32_t CLCK_LAST;
static char CLCK_KEY;

/* ---------------- program ---------------- */
void tkx_main(void) {
    tkos_fb_info_t sgs_info;

    sys_hud_hide();
    sys_fb_info(&sgs_info);
    sys_fb_fillrect(0, 0, sgs_info.w, sgs_info.h, 15);
    sys_fb_fillrect(0, 0, sgs_info.w, SGS_BANNER_H, SGS_BANNER_COL);
    sgs_mid = sys_marquee_create(0, 0, (int)sgs_info.w, SGS_BANNER_H,
                                 "PROGRAM - CLOCK", SGS_BANNER_FG, SGS_BANNER_COL, 8);
    sys_con_setcursor(0, 1);
    sys_con_setcolor(0, 15);
    sys_kbcursor(1);          /* varsayilan: klavye imleci acik (KbOff() ile kapanir) */

    sgs_color(7, 5);
    CLCK_LAST = 99;
    CLCK_KEY = 0;
    while (!(CLCK_KEY == '\033')) {
        CLCK_SEC = sgs_clock(SGS_SEC);
        if (CLCK_SEC != CLCK_LAST) {
            CLCK_LAST = CLCK_SEC;
            CLCK_HOUR = sgs_clock(SGS_HOUR);
            CLCK_MIN = sgs_clock(SGS_MIN);
            sys_con_setcursor(36, 29);
            if (CLCK_HOUR < 10) {
                sys_write("0");
            }
            sgs_put_u(CLCK_HOUR);
            sys_write(":");
            if (CLCK_MIN < 10) {
                sys_write("0");
            }
            sgs_put_u(CLCK_MIN);
            sys_write(":");
            if (CLCK_SEC < 10) {
                sys_write("0");
            }
            sgs_put_u(CLCK_SEC);
        }
        CLCK_KEY = sgs_key_get();
        SGS_YIELD();
    }

    sgs_quit();
}
