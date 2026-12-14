#pragma once
#include "tkx_api.h"
#include "colors.h"

static const tkos_api_t *g_tkos_api;

void tkx_main(void);

void _start(unsigned long api_ptr) {
    g_tkos_api = (const tkos_api_t *)api_ptr;
    tkx_main();
}

static inline void sys_exit(int code) { (void)code; g_tkos_api->exit(); }
static inline void sys_write(const char *s) { g_tkos_api->write(s); }
static inline void sys_putc(char c) { g_tkos_api->putc(c); }
static inline void sys_sleep_ms(unsigned long ms) { g_tkos_api->sleep_ms(ms); }
static inline void sys_yield(void) { g_tkos_api->yield(); }
static inline unsigned long sys_getpid(void) { return g_tkos_api->getpid(); }
static inline void *sys_alloc(unsigned long sz) { return g_tkos_api->alloc(sz); }
static inline void sys_free(void *p) { g_tkos_api->free(p); }
static inline unsigned long sys_uptime_ms(void) { return g_tkos_api->uptime_ms(); }

static inline int sys_kbd_focus(void) { return g_tkos_api->kbd_focus(); }
static inline void sys_kbd_unfocus(void) { g_tkos_api->kbd_unfocus(); }
static inline char sys_getc(void) { return g_tkos_api->getc(); }
static inline int sys_kbhit(void) { return g_tkos_api->kbhit(); }

static inline void sys_con_clear(void) { g_tkos_api->con_clear(); }
static inline void sys_con_setcolor(unsigned long fg, unsigned long bg) {
    g_tkos_api->con_setcolor((unsigned char)fg, (unsigned char)bg);
}
static inline void sys_con_setcursor(unsigned long col, unsigned long row) {
    g_tkos_api->con_setcursor((unsigned int)col, (unsigned int)row);
}
static inline void sys_con_getcursor(unsigned long *col, unsigned long *row) {
    unsigned int c = 0, r = 0;
    g_tkos_api->con_getcursor(&c, &r);
    if (col) *col = c;
    if (row) *row = r;
}

typedef struct { unsigned long w, h, bpp; } tkos_fb_info_t;

static inline void sys_fb_info(tkos_fb_info_t *out) {
    unsigned int w = 0, h = 0, bpp = 0;
    g_tkos_api->fb_info(&w, &h, &bpp);
    if (out) { out->w = w; out->h = h; out->bpp = bpp; }
}
static inline void sys_fb_putpixel(unsigned long x, unsigned long y, unsigned long color) {
    g_tkos_api->fb_putpixel((unsigned int)x, (unsigned int)y, (unsigned char)color);
}
static inline unsigned long sys_fb_getpixel(unsigned long x, unsigned long y) {
    return g_tkos_api->fb_getpixel((unsigned int)x, (unsigned int)y);
}
static inline void sys_fb_fillrect(unsigned long x, unsigned long y,
                                    unsigned long w, unsigned long h, unsigned long color) {
    g_tkos_api->fb_fillrect((unsigned int)x, (unsigned int)y,
                            (unsigned int)w, (unsigned int)h, (unsigned char)color);
}

#define TKOS_MOUSE_BTN_LEFT 0x01
#define TKOS_MOUSE_BTN_RIGHT 0x02
#define TKOS_MOUSE_BTN_MIDDLE 0x04

typedef struct { long x, y; unsigned long buttons; } tkos_mouse_state_t;

static inline void sys_mouse_state(tkos_mouse_state_t *out) {
    int32_t x = 0, y = 0; uint8_t b = 0;
    g_tkos_api->mouse_state(&x, &y, &b);
    if (out) { out->x = x; out->y = y; out->buttons = b; }
}

static inline void sys_snd_freq(unsigned long hz) { g_tkos_api->snd_freq((unsigned int)hz); }
static inline void sys_snd_stop(void) { g_tkos_api->snd_freq(0); }

static inline unsigned long sys_rand(void) { return g_tkos_api->rand(); }

typedef struct {
    unsigned long year, month, day, hour, min, sec;
} tkos_rtc_t;

static inline void sys_get_rtc(tkos_rtc_t *out) {
    uint64_t p = g_tkos_api->get_rtc();
    if (out) {
        out->year = (unsigned long)((p >> 48) & 0xFFFFu);
        out->month = (unsigned long)((p >> 40) & 0xFFu);
        out->day = (unsigned long)((p >> 32) & 0xFFu);
        out->hour = (unsigned long)((p >> 24) & 0xFFu);
        out->min = (unsigned long)((p >> 16) & 0xFFu);
        out->sec = (unsigned long)((p >> 8) & 0xFFu);
    }
}

#define TKOS_DRIVE_PRIMARY 0
#define TKOS_DRIVE_SECONDARY 1

static inline long sys_fsize(unsigned long drive, const char *name) {
    return (long)g_tkos_api->fsize((unsigned int)drive, name);
}
static inline long sys_fread(unsigned long drive, const char *name, void *buf, unsigned long cap) {
    return (long)g_tkos_api->fread((unsigned int)drive, name, buf, (unsigned int)cap);
}
static inline int sys_fwrite(unsigned long drive, const char *name, const void *data, unsigned long len) {
    return g_tkos_api->fwrite((unsigned int)drive, name, data, (unsigned int)len);
}
static inline int sys_fdelete(unsigned long drive, const char *name) {
    return g_tkos_api->fdelete((unsigned int)drive, name);
}

static inline void sys_hud_hide(void) { g_tkos_api->hud_hide(); }
static inline void sys_hud_show(void) { g_tkos_api->hud_show(); }

static inline int sys_marquee_create(int x, int y, int w, int h,
                                      const char *text,
                                      unsigned char fg, unsigned char bg,
                                      int speed_div) {
    tkos_marquee_params_t p;
    p.x = x; p.y = y; p.w = w; p.h = h;
    p.text = text; p.fg = fg; p.bg = bg; p.speed_div = speed_div;
    return g_tkos_api->marquee_create(&p);
}
static inline void sys_marquee_destroy(int id) { g_tkos_api->marquee_destroy(id); }


static inline void sys_kbcursor(int on) { g_tkos_api->kbcursor(on); }


static inline void sys_fb_text(unsigned long x, unsigned long y, const char *s,
                                unsigned long fg, unsigned long bg, unsigned long maxw) {
    g_tkos_api->fb_text((unsigned int)x, (unsigned int)y, s,
                        (unsigned char)fg, (unsigned char)bg, (unsigned int)maxw);
}


static inline unsigned long sys_scr_text(char *buf, unsigned long cap, unsigned long first_row) {
    return g_tkos_api->scr_text(buf, (unsigned int)cap, (unsigned int)first_row);
}



static inline int sys_syscmd(const char *cmd) { return g_tkos_api->syscmd(cmd); }


static inline unsigned long sys_mouse_dclick(long *x, long *y) {
    int32_t ix = 0, iy = 0;
    unsigned long seq = g_tkos_api->mouse_dclick(&ix, &iy);
    if (x) *x = ix;
    if (y) *y = iy;
    return seq;
}


static inline void sys_con_print_at(unsigned long col, unsigned long row, const char *s,
                                     unsigned long fg, unsigned long bg) {
    g_tkos_api->con_print_at((unsigned int)col, (unsigned int)row, s,
                             (unsigned char)fg, (unsigned char)bg);
}


static inline void sys_con_vp_origin(unsigned long *col0, unsigned long *row0) {
    unsigned int c = 0, r = 0;
    g_tkos_api->con_vp_origin(&c, &r);
    if (col0) *col0 = c;
    if (row0) *row0 = r;
}


static inline int sys_wav_back_play(unsigned long drive, const char *name) {
    return g_tkos_api->wav_back_play((unsigned int)drive, name);
}
static inline void sys_wav_stop(void) { g_tkos_api->wav_stop(); }


static inline int sys_win_claim(int side, tkos_win_t *out) { return g_tkos_api->win_claim(side, out); }
static inline void sys_win_release(void) { g_tkos_api->win_release(); }
static inline void sys_con_vp_size(unsigned long *cols, unsigned long *rows) {
    unsigned int c = 0, r = 0;
    g_tkos_api->con_vp_size(&c, &r);
    if (cols) *cols = c;
    if (rows) *rows = r;
}



#define TKOS_CTRL_KEY_3 0x1C
#define TKOS_CTRL_KEY_4 0x1D
#define TKOS_CTRL_KEY_5 0x1E



#define TKOS_KEY_UP 0xB0
#define TKOS_KEY_DOWN 0xB1
#define TKOS_KEY_PGUP 0xB2
#define TKOS_KEY_PGDN 0xB3
#define TKOS_KEY_HOME 0xB4
#define TKOS_KEY_END 0xB5
