#pragma once
#include "types.h"
#include "fat16.h"

typedef struct {
    int32_t x, y, w, h;
    const char *text;
    uint8_t fg, bg;
    int32_t speed_div;
} tkos_marquee_params_t;



typedef struct {
    int32_t mx, my, mw, mh;
    uint32_t col0, row0, cols, rows;
} tkos_win_t;

typedef struct tkos_api {

    void (*exit)(void);
    void (*sleep_ms)(uint64_t ms);
    void (*yield)(void);
    uint32_t (*getpid)(void);
    uint64_t (*uptime_ms)(void);


    void *(*alloc)(uint64_t size);
    void (*free)(void *ptr);


    int (*kbd_focus)(void);
    void (*kbd_unfocus)(void);
    char (*getc)(void);
    int (*kbhit)(void);


    void (*write)(const char *s);
    void (*putc)(char c);
    void (*con_clear)(void);
    void (*con_setcolor)(uint8_t fg, uint8_t bg);
    void (*con_setcursor)(uint32_t col, uint32_t row);
    void (*con_getcursor)(uint32_t *col, uint32_t *row);


    void (*fb_info)(uint32_t *w, uint32_t *h, uint32_t *bpp);
    void (*fb_putpixel)(uint32_t x, uint32_t y, uint8_t color);
    uint8_t (*fb_getpixel)(uint32_t x, uint32_t y);
    void (*fb_fillrect)(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint8_t color);


    void (*mouse_state)(int32_t *x, int32_t *y, uint8_t *buttons);


    void (*snd_freq)(uint32_t hz);


    uint32_t (*rand)(void);
    uint64_t (*get_rtc)(void);


    int64_t (*fsize)(uint32_t drive, const char *name);
    int64_t (*fread)(uint32_t drive, const char *name, void *buf, uint32_t cap);
    int (*fwrite)(uint32_t drive, const char *name, const void *data, uint32_t len);
    int (*fdelete)(uint32_t drive, const char *name);


    void (*hud_hide)(void);
    void (*hud_show)(void);


    int (*marquee_create)(const tkos_marquee_params_t *params);
    void (*marquee_destroy)(int id);

    void (*kbcursor)(int on);



    void (*fb_text)(uint32_t x, uint32_t y, const char *s,
                    uint8_t fg, uint8_t bg, uint32_t maxw);



    uint32_t (*scr_text)(char *buf, uint32_t cap, uint32_t first_row);

    int (*syscmd)(const char *cmd);


    uint32_t (*mouse_dclick)(int32_t *x, int32_t *y);


    void (*con_print_at)(uint32_t col, uint32_t row, const char *s, uint8_t fg, uint8_t bg);


    void (*con_vp_origin)(uint32_t *col0, uint32_t *row0);

    int (*wav_back_play)(uint32_t drive, const char *name);


    void (*wav_stop)(void);

    int (*win_claim)(int side, tkos_win_t *out);


    void (*win_release)(void);


    void (*con_vp_size)(uint32_t *cols, uint32_t *rows);
} tkos_api_t;

extern const tkos_api_t g_tkos_api_table;



fat16_volume_t *kernel_get_volume(int drive);
uint64_t kernel_get_rtc_packed(void);
void kernel_hud_hide(void);
void kernel_hud_show(void);
int kernel_syscmd(const char *cmd);
int kernel_win_claim(int side, tkos_win_t *out);
void kernel_win_release(void);
