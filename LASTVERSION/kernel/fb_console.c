#include "fb_console.h"
#include "framebuffer.h"
#include "font.h"
#include "marquee.h"
#include "pit.h"
#include "types.h"

#define FONT_W 8
#define FONT_H 8
#define COLS (640 / FONT_W)
#define ROWS (480 / FONT_H)

static uint32_t cur_col = 0;
static uint32_t cur_row = 0;
static uint8_t color_fg = 0;
static uint8_t color_bg = 15;




static uint32_t vp_col0 = 0;
static uint32_t vp_row0 = 0;
static uint32_t vp_cols = COLS;
static uint32_t vp_rows = ROWS;

#define CUR_BLINK_MS 500
#define CUR_COL_YELLOW 14
#define CUR_COL_BLACK 0

static volatile int cur_enabled = 0;
static volatile int cur_busy = 0;
static int cur_drawn = 0;
static int cur_phase = 0;
static uint32_t cur_px = 0, cur_py = 0;
static uint64_t cur_last_tick = 0;
static uint8_t cur_save[8][8];

static inline uint32_t cur_irq_save(void) {
    uint32_t flags;
    __asm__ volatile ("pushfl\n\tpopl %0\n\tcli" : "=r"(flags) :: "memory");
    return flags;
}

static inline void cur_irq_restore(uint32_t flags) {
    __asm__ volatile ("pushl %0\n\tpopfl" :: "r"(flags) : "memory", "cc");
}

static void cur_erase(void) {
    if (!cur_drawn) return;
    for (uint32_t y = 0; y < 8; y++)
        for (uint32_t x = 0; x < 8; x++)
            fb_put_pixel(cur_px + x, cur_py + y, cur_save[y][x]);
    cur_drawn = 0;
}

static void cur_draw(void) {
    if (!cur_enabled || cur_drawn || !fb_ready()) return;
    cur_px = (vp_col0 + cur_col) * FONT_W;
    cur_py = (vp_row0 + cur_row) * FONT_H;
    uint8_t color = cur_phase ? CUR_COL_BLACK : CUR_COL_YELLOW;
    for (uint32_t y = 0; y < 8; y++) {
        for (uint32_t x = 0; x < 8; x++) {
            cur_save[y][x] = fb_get_pixel(cur_px + x, cur_py + y);
            fb_put_pixel(cur_px + x, cur_py + y, color);
        }
    }
    cur_drawn = 1;
}


static void cur_begin(void) {
    cur_busy++;
    cur_erase();
}

static void cur_end(void) {
    if (cur_busy == 1) cur_draw();
    cur_busy--;
}

void con_cursor_enable(int on) {
    cur_busy++;
    if (on) {
        if (!cur_enabled) {
            cur_enabled = 1;
            cur_phase = 0;
            cur_last_tick = pit_get_ticks();
        }
        if (cur_busy == 1) cur_draw();
    } else {
        cur_erase();
        cur_enabled = 0;
    }
    cur_busy--;
}


void con_cursor_reset(void) {
    cur_enabled = 0;
    cur_drawn = 0;
    cur_busy = 0;
}

void con_cursor_pump(void) {
    if (!cur_enabled) return;

    uint32_t flags = cur_irq_save();
    if (!cur_busy) {
        uint64_t now = pit_get_ticks();
        if (!cur_drawn) {
            cur_last_tick = now;
            cur_draw();
        } else if (now - cur_last_tick >= CUR_BLINK_MS) {
            cur_last_tick = now;
            cur_phase = !cur_phase;
            cur_erase();
            cur_draw();
        }
    }
    cur_irq_restore(flags);
}



int con_cursor_fb_begin(uint32_t x, uint32_t y, uint32_t w, uint32_t h) {
    cur_busy++;
    if (cur_drawn && x < cur_px + 8 && x + w > cur_px &&
        y < cur_py + 8 && y + h > cur_py) {
        cur_erase();
        return 1;
    }
    cur_busy--;
    return 0;
}

void con_cursor_fb_end(int hit) {
    if (!hit) return;
    if (cur_busy == 1) cur_draw();
    cur_busy--;
}

static volatile int con_muted = 0;
static uint8_t mute_fg, mute_bg;
static uint32_t mute_col, mute_row;

void con_mute(int on) {
    if (on) {
        if (con_muted++ == 0) {
            mute_fg = color_fg; mute_bg = color_bg;
            mute_col = cur_col; mute_row = cur_row;
        }
    } else if (con_muted > 0 && --con_muted == 0) {
        color_fg = mute_fg; color_bg = mute_bg;
        cur_col = mute_col; cur_row = mute_row;
    }
}

static void render_char(uint32_t col, uint32_t row, char c, uint8_t fg, uint8_t bg) {
    const uint8_t *glyph = font_get(c);
    uint32_t px = (vp_col0 + col) * FONT_W;
    uint32_t py = (vp_row0 + row) * FONT_H;
    for (uint32_t y = 0; y < FONT_H; y++) {
        uint8_t bits = glyph[y];
        for (uint32_t x = 0; x < FONT_W; x++)
           fb_put_pixel(px + x, py + y, (bits & (1 << x)) ? fg : bg);
    }
}

static void scroll_up(void) {
    cur_row = vp_rows - 1;
    fb_fill_rect(vp_col0 * FONT_W, (vp_row0 + cur_row) * FONT_H,
                 vp_cols * FONT_W, FONT_H, color_bg);
}

void con_init(uint8_t fg, uint8_t bg) {
    color_fg = fg; color_bg = bg; cur_col = 0; cur_row = 0;
}

static void clear_raw(void) {
    fb_fill_rect(vp_col0 * FONT_W, vp_row0 * FONT_H,
                vp_cols * FONT_W, vp_rows * FONT_H, color_bg);
    cur_col = 0; cur_row = 0;
}

void con_clear(void) { if (con_muted) return; cur_begin(); clear_raw(); cur_end(); }

void con_set_color(uint8_t fg, uint8_t bg) { color_fg = fg; color_bg = bg; }
void con_set_cursor(uint32_t col, uint32_t row) {
    if (con_muted) {
        if (col < vp_cols) cur_col = col;
        if (row < vp_rows) cur_row = row;
        return;
    }
    cur_begin();
    if (col < vp_cols) cur_col = col;
    if (row < vp_rows) cur_row = row;
    cur_end();
}
void con_get_cursor(uint32_t *col, uint32_t *row) {
    if (col) *col = cur_col;
    if (row) *row = cur_row;
}

static void putchar_raw(char c) {
    if (c == '\n') {
        for (uint32_t x = cur_col; x < vp_cols; x++)
            render_char(x, cur_row, ' ', color_fg, color_bg);
        cur_col = 0; cur_row++;
        if (cur_row >= vp_rows) scroll_up();
        return;
    }
    if (c == '\r') { cur_col = 0; return; }
    if (c == '\b') {
        if (cur_col > 0) { cur_col--; render_char(cur_col, cur_row, ' ', color_fg, color_bg); }
        return;
    }
    render_char(cur_col, cur_row, c, color_fg, color_bg);
    cur_col++;
    if (cur_col >= vp_cols) { cur_col = 0; cur_row++; if (cur_row >= vp_rows) scroll_up(); }
}

void con_putchar(char c) { if (con_muted) return; cur_begin(); putchar_raw(c); cur_end(); }

void con_print(const char *str) {
    if (!str || con_muted) return;
    cur_begin();
    while (*str) putchar_raw(*str++);
    cur_end();
}

void con_print_at(uint32_t col, uint32_t row, const char *str, uint8_t fg, uint8_t bg) {
    if (!str || con_muted || col >= vp_cols || row >= vp_rows) return;
    cur_begin();
    uint32_t sc = cur_col, sr = cur_row;
    uint8_t sf = color_fg, sb = color_bg;
    cur_col = col; cur_row = row; color_fg = fg; color_bg = bg;
    while (*str && cur_col < vp_cols) putchar_raw(*str++);
    cur_col = sc; cur_row = sr; color_fg = sf; color_bg = sb;
    cur_end();
}

void con_print_hex(uint64_t val) {
    static const char hex[] = "0123456789ABCDEF";
    char buf[19];
    buf[0] = '0'; buf[1] = 'x';
    for (int i = 0; i < 16; i++)
        buf[2 + i] = hex[(val >> (60 - i * 4)) & 0xF];
    buf[18] = '\0';
    con_print(buf);
}

void con_print_dec(uint64_t val) {
    char buf[21]; int i = 20; buf[i] = '\0';
    if (val == 0) { con_putchar('0'); return; }
    while (val > 0 && i > 0) { buf[--i] = '0' + (val % 10); val /= 10; }
    con_print(&buf[i]);
}



void con_vp_origin(uint32_t *col0, uint32_t *row0) {
    if (col0) *col0 = vp_col0;
    if (row0) *row0 = vp_row0;
}

uint32_t con_cols(void) { return vp_cols; }
uint32_t con_rows(void) { return vp_rows; }

void con_render_cell(uint32_t col, uint32_t row, char c, uint8_t fg, uint8_t bg) {
    if (con_muted || col >= vp_cols || row >= vp_rows) return;
    cur_begin();
    render_char(col, row, c, fg, bg);
    cur_end();
}

void con_set_viewport(uint32_t col0, uint32_t row0, uint32_t cols, uint32_t rows) {
    if (col0 >= COLS || row0 >= ROWS) return;
    cur_begin();
    if (col0 + cols > COLS) cols = COLS - col0;
    if (row0 + rows > ROWS) rows = ROWS - row0;
    vp_col0 = col0; vp_row0 = row0; vp_cols = cols; vp_rows = rows;
    if (cur_col >= vp_cols) cur_col = 0;
    if (cur_row >= vp_rows) cur_row = 0;
    cur_end();
}

void con_reset_viewport(void) {
    cur_begin();
    vp_col0 = 0; vp_row0 = 0; vp_cols = COLS; vp_rows = ROWS;
    cur_end();
}

static char read_cell(uint32_t gx, uint32_t gy) {
    uint32_t px = gx * FONT_W, py = gy * FONT_H;
    if (marquee_overlaps((int32_t)px, (int32_t)py, FONT_W, FONT_H)) return ' ';

    uint8_t bg = fb_get_pixel(px + 7, py);
    uint8_t fg = 0;
    int have_fg = 0;
    uint8_t rows[8];

    for (uint32_t y = 0; y < 8; y++) {
        uint8_t bits = 0;
        for (uint32_t x = 0; x < 8; x++) {
            uint8_t p = fb_get_pixel(px + x, py + y);
            if (p == bg) continue;
            if (!have_fg) { fg = p; have_fg = 1; }
            else if (p != fg) return ' ';
            bits |= (uint8_t)(1u << x);
        }
        rows[y] = bits;
    }
    if (!have_fg) return ' ';

    for (int c = 0x21; c <= 0x7E; c++) {
        const uint8_t *g = font_get((char)c);
        int same = 1;
        for (int y = 0; y < 8; y++) if (g[y] != rows[y]) { same = 0; break; }
        if (same) return (char)c;
    }
    for (int i = 0; i < FONT_TR_COUNT; i++) {
        const uint8_t *g = font8x8_tr[i];
        int same = 1;
        for (int y = 0; y < 8; y++) if (g[y] != rows[y]) { same = 0; break; }
        if (same) return (char)font8x8_tr_code[i];
    }
    return ' ';
}




uint32_t con_dump_text(char *out, uint32_t cap, uint32_t first_row) {
    uint32_t n = 0, keep = 0;
    char line[COLS];

    if (!out || cap == 0) return 0;

    cur_begin();
    for (uint32_t row = first_row; row < vp_rows; row++) {
        uint32_t used = 0;
        for (uint32_t col = 0; col < vp_cols; col++) {
            char c = read_cell(vp_col0 + col, vp_row0 + row);
            line[col] = c;
            if (c != ' ') used = col + 1;
        }
        if (n + used + 1 > cap) break;
        for (uint32_t i = 0; i < used; i++) out[n++] = line[i];
        out[n++] = '\n';
        if (used) keep = n;
    }
    cur_end();
    return keep;
}
