#include "mouse.h"
#include "framebuffer.h"
#include "pit.h"
#include "types.h"

static inline void outb(uint16_t port, uint8_t val) {
    __asm__ volatile ("outb %0, %1" : : "a"(val), "Nd"(port));
}

static inline uint8_t inb(uint16_t port) {
    uint8_t ret;
    __asm__ volatile ("inb %1, %0" : "=a"(ret) : "Nd"(port));
    return ret;
}

#define PS2_DATA 0x60
#define PS2_STATUS 0x64
#define PS2_CMD 0x64

#define PS2_STATUS_OUT_FULL 0x01
#define PS2_STATUS_IN_FULL 0x02


#define PS2_CFG_KBD_IRQ 0x01
#define PS2_CFG_AUX_IRQ 0x02
#define PS2_CFG_KBD_OFF 0x10
#define PS2_CFG_AUX_OFF 0x20
#define PS2_CFG_TRANSLATE 0x40




static void ps2_wait_input(void) {
    int timeout = 100000;
    while (timeout-- && (inb(PS2_STATUS) & PS2_STATUS_IN_FULL)) { }
}

static void ps2_wait_output(void) {
    int timeout = 100000;
    while (timeout-- && !(inb(PS2_STATUS) & PS2_STATUS_OUT_FULL)) { }
}

static void ps2_flush(void) {
    int guard = 64;
    while (guard-- && (inb(PS2_STATUS) & PS2_STATUS_OUT_FULL)) {
        (void)inb(PS2_DATA);
        for (volatile int i = 0; i < 2000; i++) { }
    }
}


static void mouse_write(uint8_t data) {
    ps2_wait_input();
    outb(PS2_CMD, 0xD4);
    ps2_wait_input();
    outb(PS2_DATA, data);
}


static uint8_t ps2_read_data(void) {
    ps2_wait_output();
    return inb(PS2_DATA);
}

static uint8_t packet[3];
static uint8_t packet_index = 0;

static int32_t mouse_x = 320;
static int32_t mouse_y = 240;
static uint8_t mouse_buttons = 0;

static mouse_callback_t active_callback = 0;




#define DCLICK_MS 500
#define DCLICK_DIST 4
static volatile uint32_t dclick_seq = 0;
static int32_t dclick_x = 0, dclick_y = 0;
static int have_press = 0;
static uint64_t last_press_tick = 0;
static int32_t last_press_x = 0, last_press_y = 0;
static uint8_t prev_left = 0;

static int32_t abs32(int32_t v) { return v < 0 ? -v : v; }

#define CURSOR_W 8
#define CURSOR_H 8

static const uint8_t cursor_shape[CURSOR_H][CURSOR_W] = {
    {1,0,0,0,0,0,0,0},
    {1,1,0,0,0,0,0,0},
    {1,2,1,0,0,0,0,0},
    {1,2,2,1,0,0,0,0},
    {1,2,2,2,1,0,0,0},
    {1,2,2,2,2,1,0,0},
    {1,2,2,1,1,0,0,0},
    {1,1,0,0,1,1,0,0},
};

static int cursor_visible = 0;
static int has_saved = 0;
static int32_t saved_x = 0, saved_y = 0;
static uint8_t saved_bg[CURSOR_H][CURSOR_W];

static void cursor_restore(void) {
    if (!has_saved) return;
    for (int cy = 0; cy < CURSOR_H; cy++)
        for (int cx = 0; cx < CURSOR_W; cx++)
            fb_put_pixel(saved_x + cx, saved_y + cy, saved_bg[cy][cx]);
    has_saved = 0;
}

static void cursor_save_and_draw(int32_t x, int32_t y) {
    for (int cy = 0; cy < CURSOR_H; cy++)
        for (int cx = 0; cx < CURSOR_W; cx++)
            saved_bg[cy][cx] = fb_get_pixel(x + cx, y + cy);
    saved_x = x; saved_y = y; has_saved = 1;

    for (int cy = 0; cy < CURSOR_H; cy++) {
        for (int cx = 0; cx < CURSOR_W; cx++) {
            uint8_t px = cursor_shape[cy][cx];
            if (px == 1) fb_put_pixel(x + cx, y + cy, 0);
            else if (px == 2) fb_put_pixel(x + cx, y + cy, 15);

        }
    }
}

static void mouse_redraw_cursor(void) {
    if (!cursor_visible || !fb_ready()) return;
    cursor_restore();
    cursor_save_and_draw(mouse_x, mouse_y);
}

void mouse_show_cursor(void) {
    cursor_visible = 1;
    mouse_redraw_cursor();
}

void mouse_hide_cursor(void) {
    cursor_restore();
    cursor_visible = 0;
}

void mouse_set_callback(mouse_callback_t cb) { active_callback = cb; }
int32_t mouse_get_x(void) { return mouse_x; }
int32_t mouse_get_y(void) { return mouse_y; }
uint8_t mouse_get_buttons(void) { return mouse_buttons; }



uint32_t mouse_dclick(int32_t *x, int32_t *y) {
    uint32_t seq = dclick_seq;
    if (x) *x = dclick_x;
    if (y) *y = dclick_y;
    return seq;
}




void mouse_handler(int_frame_t *frame) {
    (void)frame;

    uint8_t data = inb(PS2_DATA);



    if (packet_index == 0 && !(data & 0x08)) {
        return;
    }

    packet[packet_index++] = data;
    if (packet_index < 3) return;
    packet_index = 0;

    uint8_t flags = packet[0];
    int32_t dx = (int32_t)packet[1];
    int32_t dy = (int32_t)packet[2];


    if (flags & 0xC0) return;

    if (flags & 0x10) dx |= (int32_t)0xFFFFFF00;
    if (flags & 0x20) dy |= (int32_t)0xFFFFFF00;

    mouse_x += dx;
    mouse_y -= dy;

    if (mouse_x < 0) mouse_x = 0;
    if (mouse_y < 0) mouse_y = 0;
    if (fb_ready()) {
        int32_t max_x = (int32_t)fb_width() - 1;
        int32_t max_y = (int32_t)fb_height() - 1;
        if (mouse_x > max_x) mouse_x = max_x;
        if (mouse_y > max_y) mouse_y = max_y;
    }

    mouse_buttons = flags & 0x07;

    {
        uint8_t left = mouse_buttons & 0x01;
        if (left && !prev_left) {
            uint64_t now = pit_get_ticks();
            if (have_press && now - last_press_tick <= DCLICK_MS &&
                abs32(mouse_x - last_press_x) <= DCLICK_DIST &&
                abs32(mouse_y - last_press_y) <= DCLICK_DIST) {
                dclick_x = mouse_x;
                dclick_y = mouse_y;
                dclick_seq++;
                have_press = 0;
            } else {
                have_press = 1;
                last_press_tick = now;
                last_press_x = mouse_x;
                last_press_y = mouse_y;
            }
        }
        prev_left = left;
    }

    mouse_redraw_cursor();

    if (active_callback) active_callback(mouse_x, mouse_y, mouse_buttons);
}




void mouse_init(void) {


    ps2_flush();

    ps2_wait_input();
    outb(PS2_CMD, 0xA8);


    ps2_wait_input();
    outb(PS2_CMD, 0x20);
    uint8_t status = ps2_read_data();




    status |= (uint8_t)(PS2_CFG_KBD_IRQ | PS2_CFG_AUX_IRQ | PS2_CFG_TRANSLATE);
    status &= (uint8_t)~(PS2_CFG_KBD_OFF | PS2_CFG_AUX_OFF);

    ps2_wait_input();
    outb(PS2_CMD, 0x60);
    ps2_wait_input();
    outb(PS2_DATA, status);


    mouse_write(0xF6);
    ps2_read_data();


    mouse_write(0xF4);
    ps2_read_data();

    packet_index = 0;
    mouse_buttons = 0;
    mouse_x = fb_ready() ? (int32_t)fb_width() / 2 : 320;
    mouse_y = fb_ready() ? (int32_t)fb_height() / 2 : 240;
}
