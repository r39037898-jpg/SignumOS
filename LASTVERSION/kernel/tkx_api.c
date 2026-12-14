#include "tkx_api.h"
#include "fb_console.h"
#include "framebuffer.h"
#include "heap.h"
#include "sched.h"
#include "task.h"
#include "pit.h"
#include "keyboard.h"
#include "mouse.h"
#include "pcspk.h"
#include "fat16.h"
#include "wav.h"
#include "marquee.h"
#include "font.h"
#include "types.h"

static uint32_t g_rand_state = 0;

static uint32_t api_rand(void) {
    if (g_rand_state == 0) {
        g_rand_state = (uint32_t)pit_get_ticks() | 1u;
    }
    uint32_t x = g_rand_state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    g_rand_state = x;
    return x;
}

static void api_exit(void) {
    keyboard_focus_release();
    task_kill(sched_get_current());
    for (;;) task_yield();
}

static uint32_t api_getpid(void) {
    task_t *cur = sched_get_current();
    return cur ? cur->task_num : 0;
}

static char api_getc(void) {
    int c;
    while ((c = keyboard_getc_nonblock()) < 0) {
        task_yield();
    }
    return (char)(uint8_t)c;
}

static void api_fb_info(uint32_t *w, uint32_t *h, uint32_t *bpp) {
    if (w) *w = fb_width();
    if (h) *h = fb_height();
    if (bpp) *bpp = fb_bpp();
}

static void api_mouse_state(int32_t *x, int32_t *y, uint8_t *buttons) {
    if (x) *x = mouse_get_x();
    if (y) *y = mouse_get_y();
    if (buttons) *buttons = mouse_get_buttons();
}

static int64_t api_fsize(uint32_t drive, const char *name) {
    fat16_volume_t *vol = kernel_get_volume((int)drive);
    fat16_dirent_t d;
    if (!vol->mounted || !fat16_find_in_root(vol, name, &d))
        return -1;
    return (int64_t)d.size;
}

static int64_t api_fread(uint32_t drive, const char *name, void *buf, uint32_t cap) {
    fat16_volume_t *vol = kernel_get_volume((int)drive);
    fat16_dirent_t d;
    if (!vol->mounted || !fat16_find_in_root(vol, name, &d))
        return -1;
    if (d.attr & FAT_ATTR_DIRECTORY)
        return -1;
    return (int64_t)fat16_read_file(vol, &d, buf, cap);
}

static int api_fwrite(uint32_t drive, const char *name, const void *data, uint32_t len) {
    fat16_volume_t *vol = kernel_get_volume((int)drive);
    if (!vol->mounted) return -1;
    return fat16_write_file(vol, name, data, len);
}

static int api_fdelete(uint32_t drive, const char *name) {
    fat16_volume_t *vol = kernel_get_volume((int)drive);
    if (!vol->mounted) return -1;
    return fat16_delete_file(vol, name);
}


static void api_fb_putpixel(uint32_t x, uint32_t y, uint8_t color) {
    int hit = con_cursor_fb_begin(x, y, 1, 1);
    fb_put_pixel(x, y, color);
    con_cursor_fb_end(hit);
}

static void api_fb_fillrect(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint8_t color) {
    int hit = con_cursor_fb_begin(x, y, w, h);
    fb_fill_rect(x, y, w, h, color);
    con_cursor_fb_end(hit);
}

static void api_fb_text(uint32_t x, uint32_t y, const char *s,
                        uint8_t fg, uint8_t bg, uint32_t maxw) {
    if (!s) return;
    uint32_t n = maxw / 8;
    int hit = con_cursor_fb_begin(x, y, n * 8, 8);
    for (uint32_t i = 0; i < n && s[i]; i++) {
        const uint8_t *glyph = font_get(s[i]);
        for (uint32_t gy = 0; gy < 8; gy++) {
            uint8_t bits = glyph[gy];
            for (uint32_t gx = 0; gx < 8; gx++)
                fb_put_pixel(x + i * 8 + gx, y + gy, (bits & (1 << gx)) ? fg : bg);
        }
    }
    con_cursor_fb_end(hit);
}

static int api_wav_back_play(uint32_t drive, const char *name) {
    fat16_volume_t *vol = kernel_get_volume((int)drive);
    fat16_dirent_t d;
    if (!name || !vol->mounted || !fat16_find_in_root(vol, name, &d) ||
        (d.attr & FAT_ATTR_DIRECTORY))
        return WAV_ERR_READ;

    if (wav_playing()) {
        wav_stop();
        uint64_t end = pit_get_ticks() + 500;
        while (wav_playing() && pit_get_ticks() < end) task_yield();
    }
    return wav_start(vol, &d, NULL);
}

static void api_con_vp_size(uint32_t *cols, uint32_t *rows) {
    if (cols) *cols = con_cols();
    if (rows) *rows = con_rows();
}

static int api_marquee_create(const tkos_marquee_params_t *p) {
    if (!p) return -1;
    return marquee_create(p->x, p->y, p->w, p->h, p->text, p->fg, p->bg, p->speed_div);
}

const tkos_api_t g_tkos_api_table = {
    .exit = api_exit,
    .sleep_ms = task_sleep,
    .yield = task_yield,
    .getpid = api_getpid,
    .uptime_ms = pit_get_ticks,

    .alloc = kmalloc,
    .free = kfree,

    .kbd_focus = keyboard_focus_take,
    .kbd_unfocus = keyboard_focus_release,
    .getc = api_getc,
    .kbhit = keyboard_kbhit,

    .write = con_print,
    .putc = con_putchar,
    .con_clear = con_clear,
    .con_setcolor = con_set_color,
    .con_setcursor = con_set_cursor,
    .con_getcursor = con_get_cursor,

    .fb_info = api_fb_info,
    .fb_putpixel = api_fb_putpixel,
    .fb_getpixel = fb_get_pixel,
    .fb_fillrect = api_fb_fillrect,

    .mouse_state = api_mouse_state,

    .snd_freq = pcspk_play_freq,

    .rand = api_rand,
    .get_rtc = kernel_get_rtc_packed,

    .fsize = api_fsize,
    .fread = api_fread,
    .fwrite = api_fwrite,
    .fdelete = api_fdelete,

    .hud_hide = kernel_hud_hide,
    .hud_show = kernel_hud_show,

    .marquee_create = api_marquee_create,
    .marquee_destroy = marquee_destroy,

    .kbcursor = con_cursor_enable,
    .fb_text = api_fb_text,
    .scr_text = con_dump_text,
    .syscmd = kernel_syscmd,
    .mouse_dclick = mouse_dclick,
    .con_print_at = con_print_at,
    .con_vp_origin = con_vp_origin,
    .wav_back_play = api_wav_back_play,
    .wav_stop = wav_stop,

    .win_claim = kernel_win_claim,
    .win_release = kernel_win_release,
    .con_vp_size = api_con_vp_size,
};
