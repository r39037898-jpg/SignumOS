#include "framebuffer.h"
#include "font.h"
#include "fb_console.h"
#include "keyboard.h"
#include "mouse.h"
#include "button.h"
#include "marquee.h"
#include "pic.h"
#include "idt.h"
#include "pit.h"
#include "alloc.h"
#include "heap.h"
#include "task.h"
#include "sched.h"
#include "string.h"
#include "types.h"
#include "pcspk.h"
#include "fat16.h"
#include "ata.h"
#include "exec.h"
#include "logo_data.h"
#include "tkx_api.h"
#include "colors.h"
#include "ac97.h"
#include "irig.h"
#include "wav.h"

static fat16_volume_t g_vol0;
static fat16_volume_t g_vol1;

#define NAV_STACK_MAX 32

typedef struct {
    uint16_t stack[NAV_STACK_MAX];
    char name_stack[NAV_STACK_MAX][FAT16_MAX_NAME];
    int depth;
} fs_nav_t;

static fs_nav_t g_nav0;
static fs_nav_t g_nav1;

fat16_volume_t *kernel_get_volume(int drive) {
    return (drive == 1) ? &g_vol1 : &g_vol0;
}

static inline void outb(uint16_t port, uint8_t val) {
    __asm__ volatile ("outb %0, %1" : : "a"(val), "Nd"(port));
}

static inline uint8_t inb(uint16_t port) {
    uint8_t ret;
    __asm__ volatile ("inb %1, %0" : "=a"(ret) : "Nd"(port));
    return ret;
}

static inline void sti(void) { __asm__ volatile ("sti"); }
static inline void cli(void) { __asm__ volatile ("cli"); }

typedef struct {
    uint8_t sec, min, hour, day, month;
    uint16_t year;
} rtc_time_t;



static inline uint32_t k_irq_save(void) {
    uint32_t flags;
    __asm__ volatile ("pushfl\n\tpopl %0\n\tcli" : "=r"(flags) :: "memory");
    return flags;
}

static inline void k_irq_restore(uint32_t flags) {
    __asm__ volatile ("pushl %0\n\tpopfl" :: "r"(flags) : "memory", "cc");
}

static uint8_t cmos_read(uint8_t reg) {
    uint32_t f = k_irq_save();
    outb(0x70, reg);
    uint8_t v = inb(0x71);
    k_irq_restore(f);
    return v;
}

static int cmos_update_in_progress(void) {
    return (cmos_read(0x0A) & 0x80) != 0;
}

static inline uint8_t bcd2bin(uint8_t v) {
    return (uint8_t)((v & 0x0F) + (v >> 4) * 10);
}

static void rtc_read_raw(rtc_time_t *t) {
    while (cmos_update_in_progress()) { }
    t->sec = cmos_read(0x00);
    t->min = cmos_read(0x02);
    t->hour = cmos_read(0x04);
    t->day = cmos_read(0x07);
    t->month = cmos_read(0x08);
    t->year = cmos_read(0x09);
}




static void rtc_read(rtc_time_t *out) {
    rtc_time_t a, b;
    rtc_read_raw(&a);
    for (;;) {
        rtc_read_raw(&b);
        if (a.sec == b.sec && a.min == b.min && a.hour == b.hour &&
            a.day == b.day && a.month == b.month && a.year == b.year) {
            break;
        }
        a = b;
    }

    uint8_t status_b = cmos_read(0x0B);

    if (!(status_b & 0x04)) {
        b.sec = bcd2bin(b.sec);
        b.min = bcd2bin(b.min);
        b.hour = (uint8_t)(bcd2bin((uint8_t)(b.hour & 0x7F)) | (b.hour & 0x80));
        b.day = bcd2bin(b.day);
        b.month = bcd2bin(b.month);
        b.year = bcd2bin((uint8_t)b.year);
    }

    if (!(status_b & 0x02) && (b.hour & 0x80)) {
        b.hour = (uint8_t)(((b.hour & 0x7F) + 12) % 24);
    }

    out->sec = b.sec;
    out->min = b.min;
    out->hour = b.hour;
    out->day = b.day;
    out->month = b.month;
    out->year = (uint16_t)(2000 + b.year);
}

uint64_t kernel_get_rtc_packed(void) {
    rtc_time_t t;
    rtc_read(&t);

    uint64_t v = 0;
    v |= (uint64_t)t.year << 48;
    v |= (uint64_t)t.month << 40;
    v |= (uint64_t)t.day << 32;
    v |= (uint64_t)t.hour << 24;
    v |= (uint64_t)t.min << 16;
    v |= (uint64_t)t.sec << 8;
    return v;
}

static const uint8_t palette[TKOS_PALETTE_COLORS][3] = {
    [TKOS_COLOR_BLACK] = { 0, 0, 0 },
    [TKOS_COLOR_NAVY] = { 0, 0, 42 },
    [TKOS_COLOR_DGREEN] = { 0, 42, 0 },
    [TKOS_COLOR_DCYAN] = { 0, 42, 42 },
    [TKOS_COLOR_DRED] = { 42, 0, 0 },
    [TKOS_COLOR_PURPLE] = { 42, 0, 42 },
    [TKOS_COLOR_BROWN] = { 42, 21, 0 },
    [TKOS_COLOR_LGRAY] = { 42, 42, 42 },
    [TKOS_COLOR_DGRAY] = { 21, 21, 21 },
    [TKOS_COLOR_BLUE] = { 21, 21, 63 },
    [TKOS_COLOR_GREEN] = { 0, 50, 8 },
    [TKOS_COLOR_CYAN] = { 0, 45, 45 },
    [TKOS_COLOR_RED] = { 63, 0, 0 },
    [TKOS_COLOR_MAGENTA] = { 63, 21, 63 },
    [TKOS_COLOR_YELLOW] = { 51, 38, 0 },
    [TKOS_COLOR_WHITE] = { 63, 63, 63 },
    [TKOS_COLOR_PINK] = { 63, 32, 48 },
    [TKOS_COLOR_AMBER] = { 63, 40, 0 },
    [TKOS_COLOR_ORANGE] = { 63, 28, 0 },
    [TKOS_COLOR_MINT] = { 16, 48, 36 },
    [TKOS_COLOR_OLIVE] = { 32, 32, 0 },
    [TKOS_COLOR_COPPER] = { 48, 24, 8 },
    [TKOS_COLOR_STBLUE] = { 17, 32, 44 },
    [TKOS_COLOR_LILAC] = { 44, 36, 52 },
    [TKOS_COLOR_EMRLD] = { 8, 36, 20 },
};

static void set_palette(void) {
    outb(0x3C8, 0);
    for (int i = 0; i < TKOS_PALETTE_COLORS; i++) {
        outb(0x3C9, palette[i][0]);
        outb(0x3C9, palette[i][1]);
        outb(0x3C9, palette[i][2]);
    }
}

static void kbd_irq_handler(int_frame_t *frame) {
    (void)frame;
    keyboard_handler();

}

#define SHELL_BUF_SIZE 256

static char shell_buf[SHELL_BUF_SIZE];
static uint32_t shell_len = 0;
static uint8_t shell_fg = 0;
static uint8_t shell_bg = 15;

static uint32_t shell_start_col = 0;
static uint32_t shell_start_row = 0;
static uint32_t shell_cursor_idx = 0;
static int shell_cursor_blink_on = 0;
static uint64_t shell_last_blink_tick = 0;

#define SHELL_CURSOR_BLINK_MS 500

#define SHELL_NAV_KEY_FIRST 0xB0
#define SHELL_NAV_KEY_LAST 0xB5
#define SHELL_FONT_W 8
#define SHELL_FONT_H 8
#define COL_CURSOR_YELLOW 14
#define COL_CURSOR_BLACK 0


#define WIN_COUNT 2
#define WIN_OUTER_BLACK 1
#define WIN_FRAME_THICK 3
#define WIN_SIDE_BORDER (WIN_OUTER_BLACK + WIN_FRAME_THICK)
#define WIN_CLOSE_W 14
#define WIN_CLOSE_H 12
#define WIN_CLOSE_MARGIN 3
#define WIN_TOP_BORDER (WIN_OUTER_BLACK + WIN_CLOSE_H + WIN_CLOSE_MARGIN * 2)
#define WIN_MARQUEE_H 8

#define COL_FRAME_ACTIVE 1
#define COL_FRAME_INACTIVE 8
#define COL_FRAME_BLACK 0
#define COL_CLOSE_FACE 7
#define COL_DESKTOP_GREEN 2

typedef struct {
    int32_t x0, y0, x1, y1;
    uint32_t vp_col0, vp_row0, vp_cols, vp_rows;
    int32_t close_x, close_y;
    int marquee_id;
    int open;


    uint32_t cur_col, cur_row;
    char buf[SHELL_BUF_SIZE];
    uint32_t len;
    uint32_t cursor_idx;
    uint32_t start_col, start_row;
} shell_window_t;

static shell_window_t g_win[WIN_COUNT];
static int g_active_win = 0;



static int g_app_win = -1;
static int g_app_was_active = 0;
static uint32_t g_demo_row_base = 56;

static void multitask_start(void);
static void multitask_stop(void);
static void shell_prompt(void);
static void shell_idx_to_colrow(uint32_t idx, uint32_t *col, uint32_t *row);
static void shell_render_cell(uint32_t idx);
static void shell_redraw_range(uint32_t from_idx, uint32_t to_idx);
static void shell_set_cursor(uint32_t new_idx);
static void shell_cursor_blink_pump(void);
static void shell_handle_click(int32_t px, int32_t py);
static void on_mouse_event(int32_t x, int32_t y, uint8_t buttons_state);
static void shell_save_active_state(void);
static void shell_load_window_state(int idx);
static void window_setup_geometry(int idx, int32_t x0, int32_t y0, int32_t x1, int32_t y1);
static void window_draw_frame(int idx);
static void window_print_prompt(int idx);
static void window_activate(int idx);
static void window_close(int idx);
static void desktop_init(void);

static volatile int splash_active = 0;
static volatile int hud_suppressed = 0;

static void shell_cmd_ab(void);
static void splash_key_handler(char c);
static void splash_exit(void);
static void shell_key_handler(char c);
static volatile int demo_tasks_running;

void kernel_hud_hide(void) {
    hud_suppressed = 1;

    for (int i = 0; i < WIN_COUNT; i++) {
        if (g_win[i].open && g_win[i].marquee_id >= 0) {
            marquee_destroy(g_win[i].marquee_id);
            g_win[i].marquee_id = -1;
        }
    }
    con_reset_viewport();
}

void kernel_hud_show(void) {
    hud_suppressed = 0;
    desktop_init();
}

static const music_note_t *melody_pending = 0;
static volatile int melody_playing = 0;

static void melody_pump(void) {
    if (!melody_pending) return;

    const music_note_t *m = melody_pending;
    melody_pending = 0;
    melody_playing = 1;

    pcspk_play_melody(m);

    melody_playing = 0;
    con_set_color(10, 15);
    con_print("[Melody Is Finished]\n");
    con_set_color(0, 15);
    shell_prompt();
}

#define SHELL_ALLOC_MAX 32

typedef struct {
    void *ptr;
    uint64_t size;
    int used;
} shell_alloc_t;

static shell_alloc_t shell_allocs[SHELL_ALLOC_MAX];


static int shell_alloc_track_add(void *ptr, uint64_t size) {
    for (int i = 0; i < SHELL_ALLOC_MAX; i++) {
        if (!shell_allocs[i].used) {
            shell_allocs[i].used = 1;
            shell_allocs[i].ptr = ptr;
            shell_allocs[i].size = size;
            return i;
        }
    }
    return -1;
}


static int shell_alloc_track_find(void *ptr) {
    for (int i = 0; i < SHELL_ALLOC_MAX; i++)
        if (shell_allocs[i].used && shell_allocs[i].ptr == ptr)
            return i;
    return -1;
}

static const char *shell_arg_after(const char *cmd, const char *word) {
    size_t wlen = strlen(word);
    if (strncmp(cmd, word, wlen) != 0) return NULL;
    if (cmd[wlen] == '\0') return cmd + wlen;
    if (cmd[wlen] != ' ') return NULL;
    const char *p = cmd + wlen + 1;
    while (*p == ' ') p++;
    return p;
}

static const char *secdisk_strip(const char *arg) {
    const char *tag = "*SECDISK";
    size_t n = strlen(tag);
    if (strncmp(arg, tag, n) != 0) return NULL;
    arg += n;
    if (*arg == '/') arg++;
    return arg;
}

static void shell_trim_trailing_slash(char *buf) {
    int i = (int)strlen(buf);
    while (i > 0 && buf[i - 1] == '/') buf[--i] = '\0';
}

static int shell_split_path(const char *arg, char *dirpart, int dirpart_cap,
                             char *filepart, int filepart_cap) {
    int len = (int)strlen(arg);
    int last_slash = -1;
    for (int i = 0; i < len; i++) if (arg[i] == '/') last_slash = i;

    if (last_slash < 0) {
        dirpart[0] = '\0';
        int j = 0;
        while (arg[j] && j < filepart_cap - 1) { filepart[j] = arg[j]; j++; }
        filepart[j] = '\0';
        return (filepart[0] != '\0') ? 0 : -1;
    }

    int dl = last_slash;
    if (dl >= dirpart_cap) dl = dirpart_cap - 1;
    memcpy(dirpart, arg, dl);
    dirpart[dl] = '\0';

    const char *fp = arg + last_slash + 1;
    int j = 0;
    while (fp[j] && j < filepart_cap - 1) { filepart[j] = fp[j]; j++; }
    filepart[j] = '\0';

    return (filepart[0] != '\0') ? 0 : -1;
}

static int shell_resolve_target_dir(fat16_volume_t *vol, fs_nav_t *nav,
                                     const char *dirpart, int is_secondary,
                                     uint16_t *out_cluster) {
    if (!dirpart[0]) { *out_cluster = nav->stack[nav->depth]; return 0; }

    const char *path; uint16_t base;
    if (is_secondary) {
        const char *rest = secdisk_strip(dirpart);
        if (!rest) return -1;
        path = rest; base = 0;
    } else if (dirpart[0] == '/') {
        path = dirpart + 1; base = 0;
    } else {
        path = dirpart; base = nav->stack[nav->depth];
    }

    return fat16_resolve_dir(vol, base, path, out_cluster);
}

static int nav_cd_path(fat16_volume_t *vol, fs_nav_t *nav, uint16_t base_cluster,
                        int base_depth, const char *path) {
    uint16_t cur = base_cluster;
    int depth = base_depth;

    const char *p = path;
    while (*p) {
        while (*p == '/') p++;
        if (!*p) break;

        char seg[FAT16_MAX_NAME];
        int i = 0;
        while (*p && *p != '/' && i < FAT16_MAX_NAME - 1) seg[i++] = *p++;
        seg[i] = '\0';

        fat16_dirent_t e;
        if (!fat16_find_in_dir(vol, cur, seg, &e)) return -1;
        if (!(e.attr & FAT_ATTR_DIRECTORY)) return -1;
        if (depth + 1 >= NAV_STACK_MAX) return -1;

        depth++;
        cur = e.first_cluster;
        nav->stack[depth] = cur;
        strncpy(nav->name_stack[depth], seg, FAT16_MAX_NAME - 1);
        nav->name_stack[depth][FAT16_MAX_NAME - 1] = '\0';
    }

    nav->depth = depth;
    return 0;
}

static void shell_cmd_cd(fat16_volume_t *vol, fs_nav_t *nav, const char *arg, int is_secondary) {
    if (!vol->mounted) {
        con_set_color(12, 15);
        con_print("[ERROR]: No Disk Or Not Formatted.\n");
        con_set_color(0, 15);
        return;
    }

    char buf[128];
    int i = 0;
    while (arg[i] && i < (int)sizeof(buf) - 1) { buf[i] = arg[i]; i++; }
    buf[i] = '\0';
    int was_absolute = (buf[0] == '/');
    shell_trim_trailing_slash(buf);
    if (was_absolute && buf[0] == '\0') { buf[0] = '/'; buf[1] = '\0'; }

    if (strcmp(buf, "$") == 0) {
        nav->depth = 0;
        return;
    }

    if (strcmp(buf, "..") == 0) {
        if (nav->depth > 0) nav->depth--;
        return;
    }

    const char *path; uint16_t base; int base_depth;
    if (is_secondary) {
        const char *rest = secdisk_strip(buf);
        if (rest) { path = rest; base = 0; base_depth = 0; }
        else { path = buf; base = nav->stack[nav->depth]; base_depth = nav->depth; }
    } else if (buf[0] == '/') {
        path = buf + 1; base = 0; base_depth = 0;
    } else {
        path = buf; base = nav->stack[nav->depth]; base_depth = nav->depth;
    }

    if (nav_cd_path(vol, nav, base, base_depth, path) != 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: Directory Not Found: '");
        con_print(arg);
        con_print("'\n");
        con_set_color(0, 15);
    }
}

static void shell_cmd_mkdir(fat16_volume_t *vol, fs_nav_t *nav, const char *arg) {
    if (!vol->mounted) {
        con_set_color(12, 15);
        con_print("[ERROR]: No Disk Or Not Formatted.\n");
        con_set_color(0, 15);
        return;
    }
    if (arg[0] == '\0') {
        con_set_color(14, 15);
        con_print("Usage: mkdir name [ex: mkdir PROJECTS]\n");
        con_set_color(0, 15);
        return;
    }

    int rc = fat16_mkdir(vol, nav->stack[nav->depth], arg);
    if (rc != 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: Directory Could Not Be Created [Exists Or Disk Full].\n");
        con_set_color(0, 15);
        return;
    }

    con_set_color(10, 15);
    con_print("Directory Created: ");
    con_print(arg);
    con_print("\n");
    con_set_color(0, 15);
}

static void shell_cmd_ls(fat16_volume_t *vol, fs_nav_t *nav, const char *arg,
                          const char *label, int is_secondary) {
    if (!vol->mounted) {
        con_set_color(12, 15);
        con_print("FAT16 Not Found [");
        con_print(label);
        con_print("]. No Disk Or Not Formatted\n");
        con_set_color(0, 15);
        return;
    }

    uint16_t list_cluster = nav->stack[nav->depth];

    if (arg[0]) {
        char buf[128];
        int i = 0;
        while (arg[i] && i < (int)sizeof(buf) - 1) { buf[i] = arg[i]; i++; }
        buf[i] = '\0';
        shell_trim_trailing_slash(buf);

        if (shell_resolve_target_dir(vol, nav, buf, is_secondary, &list_cluster) != 0) {
            con_set_color(12, 15);
            con_print("[ERROR]: Directory Not Found: '");
            con_print(arg);
            con_print("'\n");
            con_set_color(0, 15);
            return;
        }
    }

    fat16_dirent_t entries[64];
    int count = fat16_list_dir(vol, list_cluster, entries, 64);

    con_set_color(9, 15);
    con_print("FILES [");
    con_print_dec(count);
    con_print("]:\n");
    con_set_color(0, 15);

    for (int i = 0; i < count; i++) {
        if (entries[i].attr & FAT_ATTR_DIRECTORY) {
            con_set_color(9, 15);
            con_print(" [DIR] ");
        } else {
            con_set_color(0, 15);
            con_print(" ");
        }
        con_print(entries[i].name);
        con_print(" [");
        con_print_dec(entries[i].size);
        con_print(" byte]\n");
    }
    con_set_color(0, 15);
}

static void shell_cmd_cat(fat16_volume_t *vol, fs_nav_t *nav, const char *arg, int is_secondary) {
    if (!vol->mounted) {
        con_set_color(12, 15);
        con_print("FAT16 Not Found. No Disk Or Not Formatted\n");
        con_set_color(0, 15);
        return;
    }

    if (arg[0] == '\0') {
        con_set_color(14, 15);
        con_print("Usage: cat <file> [ex: cat HELLO.TXT]\n");
        con_set_color(0, 15);
        return;
    }

    char dirpart[110], filepart[FAT16_MAX_NAME];
    if (shell_split_path(arg, dirpart, sizeof(dirpart), filepart, sizeof(filepart)) != 0) {
        con_set_color(14, 15);
        con_print("Usage: cat <file>\n");
        con_set_color(0, 15);
        return;
    }

    uint16_t target;
    if (shell_resolve_target_dir(vol, nav, dirpart, is_secondary, &target) != 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: Directory Not Found\n");
        con_set_color(0, 15);
        return;
    }

    fat16_dirent_t entry;
    if (!fat16_find_in_dir(vol, target, filepart, &entry)) {
        con_set_color(14, 15);
        con_print("File Not Found: '");
        con_print(filepart);
        con_print("'\n");
        con_set_color(0, 15);
        return;
    }

    if (entry.attr & FAT_ATTR_DIRECTORY) {
        con_set_color(12, 15);
        con_print("This Is A DIR, Not a FILE.\n");
        con_set_color(0, 15);
        return;
    }

    static uint8_t file_buf[4096];
    int n = fat16_read_file(vol, &entry, file_buf, sizeof(file_buf) - 1);

    if (n < 0) {
        con_set_color(12, 15);
        con_print("FILE Read Error [disk I/O].\n");
        con_set_color(0, 15);
        return;
    }

    file_buf[n] = '\0';
    con_set_color(0, 15);
    con_print((const char *)file_buf);
    if (n > 0 && file_buf[n - 1] != '\n') con_print("\n");

    if ((uint32_t)n < entry.size) {
        con_set_color(14, 15);
        con_print("[... Size is Larger Than 4KB, has been cut...]\n");
        con_set_color(0, 15);
    }
}


static void shell_cmd_write(fat16_volume_t *vol, fs_nav_t *nav, const char *arg, int is_secondary) {
    if (!vol->mounted) {
        con_set_color(12, 15);
        con_print("FAT16 Not Found [No Disk Or Not Formatted].\n");
        con_set_color(0, 15);
        return;
    }

    const char *p = arg;
    char fname[150];
    int fi = 0;
    while (*p && *p != ' ' && fi < (int)sizeof(fname) - 1) fname[fi++] = *p++;
    fname[fi] = '\0';

    if (fi == 0) {
        con_set_color(14, 15);
        con_print("Usage: write file text [ex: write TEST.TXT Hello]\n");
        con_set_color(0, 15);
        return;
    }

    while (*p == ' ') p++;

    char dirpart[130], filepart[FAT16_MAX_NAME];
    if (shell_split_path(fname, dirpart, sizeof(dirpart), filepart, sizeof(filepart)) != 0) {
        con_set_color(14, 15);
        con_print("Usage: write file text [ex: write TEST.TXT Hello]\n");
        con_set_color(0, 15);
        return;
    }

    uint16_t target;
    if (shell_resolve_target_dir(vol, nav, dirpart, is_secondary, &target) != 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: Directory Not Found\n");
        con_set_color(0, 15);
        return;
    }

    uint32_t len = (uint32_t)strlen(p);
    int rc = fat16_write_file_in_dir(vol, target, filepart, p, len);

    if (rc != 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: Failed. [The disk may be full.]\n");
        con_set_color(0, 15);
        return;
    }

    con_set_color(10, 15);
    con_print("Written: ");
    con_print(filepart);
    con_print(" [");
    con_print_dec(len);
    con_print(" byte]\n");
    con_set_color(0, 15);
}


static void shell_cmd_rm(fat16_volume_t *vol, fs_nav_t *nav, const char *arg, int is_secondary) {
    if (!vol->mounted) {
        con_set_color(12, 15);
        con_print("[ERROR]: No Disk Or Not Formatted.\n");
        con_set_color(0, 15);
        return;
    }

    if (arg[0] == '\0') {
        con_set_color(14, 15);
        con_print("Usage: rm <file> [ex: rm TEST.TXT]\n");
        con_set_color(0, 15);
        return;
    }

    char dirpart[130], filepart[FAT16_MAX_NAME];
    if (shell_split_path(arg, dirpart, sizeof(dirpart), filepart, sizeof(filepart)) != 0) {
        con_set_color(14, 15);
        con_print("Usage: rm <file>\n");
        con_set_color(0, 15);
        return;
    }

    uint16_t target;
    if (shell_resolve_target_dir(vol, nav, dirpart, is_secondary, &target) != 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: Directory Not Found\n");
        con_set_color(0, 15);
        return;
    }

    int rc = fat16_delete_file_in_dir(vol, target, filepart);
    if (rc != 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: File Is Couldn't Deleted\n");
        con_set_color(0, 15);
        return;
    }

    con_set_color(10, 15);
    con_print("Deleted: '");
    con_print(filepart);
    con_print("'\n");
    con_set_color(0, 15);
}

typedef struct {
    fat16_volume_t *vol;
    uint16_t dir;
    char name[FAT16_MAX_NAME];
} xfer_path_t;

static int xfer_ci_eq(const char *a, const char *b) {
    for (;; a++, b++) {
        char x = *a, y = *b;
        if (x >= 'a' && x <= 'z') x = (char)(x - 32);
        if (y >= 'a' && y <= 'z') y = (char)(y - 32);
        if (x != y) return 0;
        if (!x) return 1;
    }
}


static int xfer_parse(const char *s, xfer_path_t *p) {
    const char *rest = s;
    uint16_t base;
    int drive = 0;

    if (s[0] && s[1] == ':' && ((s[0] | 0x20) == 'a' || (s[0] | 0x20) == 'b')) {
        drive = ((s[0] | 0x20) == 'b') ? 1 : 0;
        rest = s + 2;
        base = 0;
    } else {
        base = (rest[0] == '/') ? 0 : g_nav0.stack[g_nav0.depth];
    }
    p->vol = drive ? &g_vol1 : &g_vol0;
    p->name[0] = '\0';
    if (!p->vol->mounted) return -3;

    char buf[130];
    int len = (int)strlen(rest);
    if (len >= (int)sizeof(buf)) return -2;
    memcpy(buf, rest, (size_t)len + 1);

    int trailing = 0;
    while (len > 0 && buf[len - 1] == '/') { buf[--len] = '\0'; trailing = 1; }
    if (len == 0) trailing = 1;

    if (trailing)
        return fat16_resolve_dir(p->vol, base, buf, &p->dir) == 0 ? 0 : -1;

    int ls = -1;
    for (int i = 0; i < len; i++) if (buf[i] == '/') ls = i;

    const char *dirpath = "", *last = buf;
    if (ls >= 0) { buf[ls] = '\0'; dirpath = buf; last = buf + ls + 1; }

    if ((int)strlen(last) >= FAT16_MAX_NAME) return -2;
    if (fat16_resolve_dir(p->vol, base, dirpath, &p->dir) != 0) return -1;
    strcpy(p->name, last);
    return 0;
}

static void xfer_err(const char *msg) {
    con_set_color(12, 15);
    con_print("[ERROR]: ");
    con_print(msg);
    con_print("\n");
    con_set_color(0, 15);
}

static void shell_cmd_xfer(const char *arg, int is_move) {
    const char *cmdname = is_move ? "mov" : "cpy";
    char a1[130], a2[130];
    int n1 = 0, n2 = 0;
    const char *p = arg;

    while (*p && *p != ' ' && n1 < (int)sizeof(a1) - 1) a1[n1++] = *p++;
    a1[n1] = '\0';
    while (*p == ' ') p++;
    while (*p && *p != ' ' && n2 < (int)sizeof(a2) - 1) a2[n2++] = *p++;
    a2[n2] = '\0';
    while (*p == ' ') p++;

    if (n1 == 0 || n2 == 0 || *p != '\0') {
        con_set_color(14, 15);
        con_print("Usage: ");
        con_print(cmdname);
        con_print(" <src> <dst> [ex: ");
        con_print(cmdname);
        con_print(" A:/EFE.TXT B:/]\n");
        con_set_color(0, 15);
        return;
    }

    xfer_path_t src, dst;
    int rc = xfer_parse(a1, &src);
    if (rc != 0) {
        xfer_err(rc == -3 ? "No Disk Or Not Formatted" :
                 rc == -1 ? "Source Directory Not Found" : "Invalid Source Path");
        return;
    }
    rc = xfer_parse(a2, &dst);
    if (rc != 0) {
        xfer_err(rc == -3 ? "No Disk Or Not Formatted" :
                 rc == -1 ? "Target Directory Not Found" : "Invalid Target Path");
        return;
    }

    if (src.name[0] == '\0') { xfer_err("Source Must Be A File"); return; }

    fat16_dirent_t se;
    if (!fat16_find_in_dir(src.vol, src.dir, src.name, &se)) {
        con_set_color(14, 15);
        con_print("File Not Found: '");
        con_print(src.name);
        con_print("'\n");
        con_set_color(0, 15);
        return;
    }
    if (se.attr & FAT_ATTR_DIRECTORY) {
        xfer_err("Source Is A DIR (Directories Are Not Supported)");
        return;
    }


    char dname[FAT16_MAX_NAME];
    int dst_is_dir = 0;
    if (dst.name[0] == '\0') {
        dst_is_dir = 1;
    } else {
        fat16_dirent_t de;
        if (fat16_find_in_dir(dst.vol, dst.dir, dst.name, &de) && (de.attr & FAT_ATTR_DIRECTORY)) {
            dst.dir = de.first_cluster;
            dst_is_dir = 1;
        }
    }
    strcpy(dname, dst_is_dir ? se.name : dst.name);

    if (src.vol == dst.vol && src.dir == dst.dir && xfer_ci_eq(se.name, dname)) {
        xfer_err("Source And Target Are The Same File");
        return;
    }

    uint32_t size = se.size;
    uint8_t *data = NULL;
    if (size > 0) {
        data = (uint8_t *)kmalloc(size);
        if (!data) { xfer_err("Not Enough Memory For This File"); return; }
        int n = fat16_read_file(src.vol, &se, data, size);
        if (n < 0 || (uint32_t)n != size) {
            kfree(data);
            xfer_err("FILE Read Error [disk I/O]");
            return;
        }
    }

    rc = fat16_write_file_in_dir(dst.vol, dst.dir, dname, data, size);
    if (data) kfree(data);
    if (rc != 0) {
        xfer_err("Failed. [Invalid name or the disk may be full.]");
        return;
    }

    if (is_move && fat16_delete_file_in_dir(src.vol, src.dir, se.name) != 0) {
        con_set_color(14, 15);
        con_print("Copied, but the source could not be deleted: ");
        con_print(a1);
        con_print("\n");
        con_set_color(0, 15);
        return;
    }

    con_set_color(10, 15);
    con_print(is_move ? "Moved: " : "Copied: ");
    con_print(a1);
    con_print(" -> ");
    con_print(a2);
    if (dst_is_dir) {
        int l = (int)strlen(a2);
        if (l == 0 || a2[l - 1] != '/') con_print("/");
        con_print(dname);
    }
    con_print(" [");
    con_print_dec(size);
    con_print(" byte]\n");
    con_set_color(0, 15);
}


static void shell_cmd_exec(fat16_volume_t *vol, const char *arg) {
    if (arg[0] == '\0') {
        con_set_color(14, 15);
        con_print("Usage: exec file [ex: exec HELLO.TKX]\n");
        con_set_color(0, 15);
        return;
    }

    task_t *t = NULL;
    int rc = exec_load(vol, arg, &t);

    if (rc != EXEC_OK) {
        con_set_color(12, 15);
        con_print("[ERROR]: ");
        con_print(exec_strerror(rc));
        con_print("\n");
        con_set_color(0, 15);
        return;
    }


    t->user_data = (vol == &g_vol1) ? 1 : 0;

    sched_add(t);

    con_set_color(10, 15);
    con_print("Task Started [taskNum: #");
    con_print_dec(t->task_num);
    con_print("]: ");
    con_print(arg);
    con_print("\n");
    con_set_color(0, 15);
}


static void shell_cmd_alloc(const char *arg) {
    int ok;
    uint64_t size = str_to_dec(arg, &ok);

    if (!ok || size == 0) {
        con_set_color(14, 15);
        con_print("Usage: alloc size [ex: alloc 64]\n");
        con_set_color(0, 15);
        return;
    }

    void *ptr = kmalloc(size);
    if (!ptr) {
        con_set_color(12, 15);
        con_print("[ERROR]: kMalloc failed. [Memory may be full.]\n");
        con_set_color(0, 15);
        return;
    }

    if (shell_alloc_track_add(ptr, size) < 0) {


        kfree(ptr);
        con_set_color(12, 15);
        con_print("[ERROR] The operation failed.\n");
        con_set_color(0, 15);
        return;
    }

    con_set_color(9, 15);
    con_print("Allocated! address: ");
    con_print_hex((uint64_t)(uintptr_t)ptr);
    con_print(" Desired: ");
    con_print_dec(size);
    con_print(" byte, Real: ");
    con_print_dec(ksize(ptr));
    con_print(" byte\n");
    con_set_color(0, 15);
}



static void shell_cmd_free(const char *arg) {
    int ok;
    uint64_t addr = str_to_hex(arg, &ok);

    if (!ok) {
        con_set_color(14, 15);
        con_print("Usage: free address [ex: free 0x400010]\n");
        con_set_color(0, 15);
        return;
    }

    void *ptr = (void *)(uintptr_t)addr;
    int slot = shell_alloc_track_find(ptr);

    if (slot < 0) {
        con_set_color(12, 15);
        con_print("[ERROR]: This Address Isn't Allocated\n");
        con_print(" This Address Is Dangerous For Memory.\n");
        con_print(" For Safe Blocks, You can write 'allocs'.\n");
        con_set_color(0, 15);
        return;
    }

    uint64_t size = shell_allocs[slot].size;
    kfree(ptr);
    shell_allocs[slot].used = 0;

    con_set_color(10, 15);
    con_print("Released! Address: ");
    con_print_hex(addr);
    con_print(" [");
    con_print_dec(size);
    con_print(" byte]\n");
    con_set_color(0, 15);
}


static void shell_cmd_allocs(void) {
    int count = 0;

    con_set_color(15, 13);
    con_print("Active Shell Allocates:\n");
    con_set_color(11, 15);
    for (int i = 0; i < SHELL_ALLOC_MAX; i++) {
        if (!shell_allocs[i].used) continue;
        count++;
        con_print(" ");
        con_print_hex((uint64_t)(uintptr_t)shell_allocs[i].ptr);
        con_print(" ");
        con_print_dec(shell_allocs[i].size);
        con_print(" byte\n");
    }
    if (count == 0) con_print(" (yok)\n");

    con_print("Heap Usage: ");
    con_print_dec(heap_get_used());
    con_print(" / ");
    con_print_dec(heap_get_total());
    con_print(" byte [Total]\n");
    con_set_color(0, 15);
}

static void splash_draw_logo(void) {
    uint32_t ox = (fb_width() - LOGO_W) / 2;
    uint32_t oy = (fb_height() - LOGO_H) / 2;

    for (uint32_t y = 0; y < LOGO_H; y++) {
        for (uint32_t x = 0; x < LOGO_W; x++) {
            fb_put_pixel(ox + x, oy + y, logo_pixels[y * LOGO_W + x]);
        }
    }
}


static void splash_key_handler(char c) {
    if (c == 0x1B) {
        splash_exit();
    }

}


static void shell_cmd_ab(void) {



    if (melody_playing) {
        con_set_color(12, 15);
        con_print("You can't show AB screen while melody is playing. \n");
        con_set_color(0, 15);
        return;
    }
    if (demo_tasks_running) {
        con_set_color(14, 15);
        con_print("You can't show AB screen while tskdemo is running.\n");
        con_set_color(0, 15);
        return;
    }

    splash_active = 1;

    mouse_hide_cursor();
    marquee_pause();

    fb_fill(15);
    splash_draw_logo();

    keyboard_set_callback(splash_key_handler);
}


static void splash_exit(void) {
    splash_active = 0;

    marquee_resume();
    desktop_init();
}

static volatile int live_pending = 0;
static volatile int live_active = 0;
static volatile int live_stop_req = 0;
static uint64_t live_next_poll = 0;
static char live_clock[9];

#define LIVE_BG TKOS_COLOR_WHITE
#define LIVE_FG TKOS_COLOR_BLACK
#define LIVE_SCALE 8
#define LIVE_CLOCK_Y 150

static void live_key_handler(char c) {
    if (c == 0x1B) live_stop_req = 1;
}

static void live_draw_big(uint32_t x, uint32_t y, char c) {
    const uint8_t *g = font_get(c);
    for (uint32_t row = 0; row < 8; row++)
        for (uint32_t col = 0; col < 8; col++)
            fb_fill_rect(x + col * LIVE_SCALE, y + row * LIVE_SCALE, LIVE_SCALE, LIVE_SCALE,
                         (g[row] & (1u << col)) ? LIVE_FG : LIVE_BG);
}

static void live_print_center(uint32_t row, const char *s, uint8_t fg) {
    uint32_t len = (uint32_t)strlen(s);
    uint32_t cols = con_cols();
    con_print_at(len < cols ? (cols - len) / 2 : 0, row, s, fg, LIVE_BG);
}

static void live_put_num(char *d, uint32_t v, int digits) {
    for (int i = digits - 1; i >= 0; i--) { d[i] = (char)('0' + v % 10); v /= 10; }
}

static void live_enter(void) {
    live_pending = 0;

    kernel_hud_hide();
    mouse_hide_cursor();
    fb_fill(LIVE_BG);

    for (int i = 0; i < 8; i++) live_clock[i] = ' ';
    live_clock[8] = '\0';


    live_print_center(52,
        "SES TONUNDAN SAAT B" "\x98" "LG" "\x98" "S" "\x98" " " "\x98" "LET" "\x98" "LMEKTED" "\x98" "R. RECEIVER SES " "\x80" "IKI" "\x9E" "I IRIG-B UYUMLU",
        TKOS_COLOR_RED);
    live_print_center(53,
        "SAATLERE BA" "\xA6" "LANDI" "\xA6" "INDA, SAAT B" "\x98" "LG" "\x98" "S" "\x98" " OTOMAT" "\x98" "K OLARAK G" "\x9A" "NCELLENMEKTED" "\x98" "R.",
        TKOS_COLOR_RED);
    live_print_center(56, "ESC: cikis", TKOS_COLOR_DGRAY);

    live_next_poll = 0;
    live_stop_req = 0;
    keyboard_set_callback(live_key_handler);
    live_active = 1;
}

static void live_pump(void) {
    if (live_pending && !live_active) { live_enter(); return; }
    if (!live_active) return;

    if (live_stop_req) {
        live_stop_req = 0;
        live_active = 0;
        irig_stop();
        kernel_hud_show();
        return;
    }

    uint64_t now = pit_get_ticks();
    if (now < live_next_poll) return;
    live_next_poll = now + 20;

    uint64_t p = kernel_get_rtc_packed();
    uint32_t hh = (uint32_t)(p >> 24) & 0xFF;
    uint32_t mm = (uint32_t)(p >> 16) & 0xFF;
    uint32_t ss = (uint32_t)(p >> 8) & 0xFF;

    char clk[9];
    live_put_num(&clk[0], hh, 2); clk[2] = ':';
    live_put_num(&clk[3], mm, 2); clk[5] = ':';
    live_put_num(&clk[6], ss, 2); clk[8] = '\0';

    uint32_t x0 = (fb_width() - 8 * 8 * LIVE_SCALE) / 2;
    for (int i = 0; i < 8; i++) {
        if (clk[i] != live_clock[i]) {
            live_draw_big(x0 + (uint32_t)i * 8 * LIVE_SCALE, LIVE_CLOCK_Y, clk[i]);
            live_clock[i] = clk[i];
        }
    }
}




static int g_ac97_err = AC97_ERR_NO_DEVICE;

static void shell_msg(uint8_t fg, const char *s) {
    con_set_color(fg, 15);
    con_print(s);
    con_set_color(0, 15);
}

static void shell_cmd_ac97(const char *arg) {
    if (arg[0] == '\0') {
        if (ac97_ready()) {
            shell_msg(10, "[Ready]\n");
        } else {
            con_set_color(12, 15);
            con_print("[ERROR]: ");
            con_print(ac97_strerror(g_ac97_err));
            con_print("\n");
            con_set_color(0, 15);
        }
        return;
    }

    if (!ac97_ready()) {
        shell_msg(12, "[ERROR]: NOT Ready.\n");
        return;
    }

    const char *a;
    if ((a = shell_arg_after(arg, "tone")) != NULL) {
        int ok;
        uint64_t ms = a[0] ? str_to_dec(a, &ok) : 1000;
        if (a[0] && !ok) { shell_msg(14, "Usage: ac97 tone [ms]\n"); return; }
        if (ms > 10000) ms = 10000;
        int rc = audio_tone_start((uint32_t)ms);
        if (rc == IRIG_ERR_BUSY) shell_msg(14, "another audio media is playing now.\n");
        else if (rc != IRIG_OK) shell_msg(12, "[ERROR]: couldnt started\n");
        else {
            con_set_color(10, 15);
            con_print("1 kHz test sound: ");
            con_print_dec(ms);
            con_print(" ms\n");
            con_set_color(0, 15);
        }
        return;
    }

    if ((a = shell_arg_after(arg, "vol")) != NULL) {
        int ok;
        uint64_t v = str_to_dec(a, &ok);
        if (!ok || v > 31) { shell_msg(14, "Usage: ac97 vol 0-31\n"); return; }
        ac97_set_volume((uint8_t)v);
        con_set_color(10, 15);
        con_print("SoundLevel: ");
        con_print_dec(v);
        con_print("\n");
        con_set_color(0, 15);
        return;
    }

    shell_msg(14, "Usage: ac97 | ac97 tone [ms] | ac97 vol 0-31\n");
}

static void shell_cmd_irig(const char *arg) {
    if (strcmp(arg, "test") == 0) {
        int rc = irig_selftest();
        if (rc == 0) shell_msg(10, "IRIG-B codec test: SUCCESS\n");
        else {
            con_set_color(12, 15);
            con_print("IRIG-B codec test: ERROR (# ");
            con_print_dec((uint64_t)rc);
            con_print(")\n");
            con_set_color(0, 15);
        }
        return;
    }

    if (strcmp(arg, "live") == 0) {
        if (live_active || live_pending || demo_tasks_running ||
            melody_playing || melody_pending || splash_active) {
            shell_msg(14, "you cant start it now.\n");
            return;
        }
        int rc = irig_start(IRIG_FOREVER);
        if (rc == IRIG_ERR_NO_AUDIO) {
            shell_msg(12, "[ERROR]: AC97 hazir degil. 'ac97' ile durumu gor.\n");
        } else if (rc == IRIG_ERR_BUSY) {
            shell_msg(14, "[ERROR]: Another audio media is playing\n");
        } else if (rc != IRIG_OK) {
            shell_msg(12, "[ERROR]: IRIG-B couldnt started\n");
        } else {
            live_pending = 1;
        }
        return;
    }

    if (strcmp(arg, "stop") == 0) {
        irig_stop();
        shell_msg(10, "IRIG-B Terminated.\n");
        return;
    }

    if (strcmp(arg, "status") == 0) {
        con_set_color(11, 15);
        con_print(audio_busy_now() ? "IRIG-B: working: "
                                   : "IRIG-B: idle: ");
        con_print_dec(irig_frames_sent());
        con_print("\n");
        con_set_color(0, 15);
        return;
    }

    uint64_t secs = 10;
    if (arg[0]) {
        int ok;
        secs = str_to_dec(arg, &ok);
        if (!ok || secs == 0 || secs > 3600) {
            shell_msg(14, "Usage: irig [sn 1-3600] | live | stop | status | test\n");
            return;
        }
    }

    int rc = irig_start((uint32_t)secs);
    if (rc == IRIG_ERR_NO_AUDIO) {
        shell_msg(12, "[ERROR]: Isn't ready.\n");
    } else if (rc == IRIG_ERR_BUSY) {
        shell_msg(14, "Another audio media is playing\n");
    } else if (rc != IRIG_OK) {
        shell_msg(12, "[ERROR]: Couldnt started\n");
    } else {
        con_set_color(10, 15);
        con_print("IRIG-B120 is playing: ");
        con_print_dec(secs);
        con_print(" second\n");
        con_set_color(0, 15);
    }
}




static void shell_cmd_wav_play(fat16_volume_t *vol, fs_nav_t *nav, const char *arg, int is_secondary) {
    const char *name = is_secondary ? "wav_play2" : "wav_play";

    if (!vol->mounted) {
        con_set_color(12, 15);
        con_print("FAT16 Not Found. No Disk Or Not Formatted\n");
        con_set_color(0, 15);
        return;
    }

    char dirpart[110], filepart[FAT16_MAX_NAME];
    if (arg[0] == '\0' ||
        shell_split_path(arg, dirpart, sizeof(dirpart), filepart, sizeof(filepart)) != 0) {
        con_set_color(14, 15);
        con_print("Usage: ");
        con_print(name);
        con_print(" <file> [ex: ");
        con_print(name);
        con_print(" SES.WAV]\n");
        con_set_color(0, 15);
        return;
    }

    uint16_t target;
    if (shell_resolve_target_dir(vol, nav, dirpart, is_secondary, &target) != 0) {
        shell_msg(12, "[ERROR]: Directory Not Found\n");
        return;
    }

    fat16_dirent_t entry;
    if (!fat16_find_in_dir(vol, target, filepart, &entry)) {
        con_set_color(14, 15);
        con_print("File Not Found: '");
        con_print(filepart);
        con_print("'\n");
        con_set_color(0, 15);
        return;
    }

    if (entry.attr & FAT_ATTR_DIRECTORY) {
        shell_msg(12, "This Is A DIR, Not a FILE.\n");
        return;
    }

    wav_info_t info;
    int rc = wav_start(vol, &entry, &info);
    if (rc == WAV_ERR_BUSY) {
        shell_msg(14, "Baska bir ses isi suruyor (WAV ise ESC, IRIG ise 'irig stop').\n");
        return;
    }
    if (rc != WAV_OK) {
        con_set_color(12, 15);
        con_print("[ERROR]: ");
        con_print(wav_strerror(rc));
        con_print("\n");
        con_set_color(0, 15);
        return;
    }

    uint32_t t10 = info.frames * 10 / info.rate;
    con_set_color(10, 15);
    con_print("WAV Playing: ");
    con_print(filepart);
    con_print(" [");
    con_print_dec(info.rate);
    con_print(" Hz, ");
    con_print_dec(info.bits);
    con_print(" bit, ");
    if (info.channels == 1) con_print("mono");
    else if (info.channels == 2) con_print("stereo");
    else { con_print_dec(info.channels); con_print(" kanal"); }
    con_print(", ");
    con_print_dec(t10 / 10);
    con_print(".");
    con_print_dec(t10 % 10);
    con_print(" sn]\n");
    con_print("ESC for STOP\n");
    con_set_color(0, 15);
}

static void shell_exec(const char *cmd) {
    if (!cmd || cmd[0] == '\0') return;


    if (strcmp(cmd, "clear") == 0) {
        con_clear();
        return;
    }


    if (strcmp(cmd, "ab") == 0) {
        shell_cmd_ab();
        return;
    }


    if (strcmp(cmd, "help") == 0) {
        con_set_color(9, 15);
        con_print("Help Menu\n");
        con_set_color(10, 15);
        con_print(" help\n");
        con_print(" clear\n");

        con_print(" mem\n");
        con_print(" heap\n");
        con_print(" alloc\n");
        con_print(" free\n");
        con_print(" allocs\n");
        con_print(" tasks\n");
        con_print(" uptime\n");
        con_print(" play\n");
        con_print(" ls\n");
        con_print(" cat\n");
        con_print(" ls2\n");
        con_print(" cat2\n");
        con_print(" write\n");
        con_print(" rm\n");
        con_print(" write2\n");
        con_print(" rm2\n");
        con_print(" mov\n");
        con_print(" cpy\n");
        con_print(" cd\n");
        con_print(" cd2\n");
        con_print(" mkdir\n");
        con_print(" mkdir2\n");
	con_print(" exec\n");
	con_print(" exec2\n");
        con_print(" wav_play\n");
        con_print(" wav_play2\n");
        con_print(" ac97\n");
        con_print(" irig\n");
        con_print(" reboot\n");
	con_print(" mel.[melodyname]\n");
        return;
    }


    if (strcmp(cmd, "mem") == 0) {
        con_set_color(11, 15);
        alloc_print_stats();
        con_set_color(0, 15);
        return;
    }


    if (strcmp(cmd, "heap") == 0) {
        con_set_color(11, 15);
        heap_print_stats();
        con_set_color(0, 15);
        return;
    }


    {
        const char *arg = shell_arg_after(cmd, "alloc");
        if (arg) { shell_cmd_alloc(arg); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "free");
        if (arg) { shell_cmd_free(arg); return; }
    }


    if (strcmp(cmd, "allocs") == 0) {
        shell_cmd_allocs();
        return;
    }


    if (strcmp(cmd, "tasks") == 0) {
        con_set_color(11, 15);
        sched_print_tasks();
        con_set_color(0, 15);
        return;
    }


    if (strcmp(cmd, "tskdemo") == 0) {
        multitask_start();
        return;
    }


    if (strcmp(cmd, "multistop") == 0) {
        multitask_stop();
        return;
    }

    if (strcmp(cmd, "play") == 0) {
        if (melody_playing) {
            con_set_color(14, 15);
            con_print("melody is already playing.\n");
            con_set_color(0, 15);
            return;
        }
        con_set_color(15, 13);
        con_print("Playing;");
	con_set_color(0, 15);
	con_print(" ");
	con_set_color(15, 9);
	con_print("[IDLE]");
	con_set_color(15, 15);
	con_print("\n");
        con_set_color(0, 15);
        melody_pending = melody_custom;
        return;
    }

    if (strcmp(cmd, "mel.speciality") == 0) {
	    con_set_color(15, 13);
	    con_print("Playing;");
	    con_set_color(0, 15);
	    con_print(" ");
	    con_set_color(15, 9);
	    con_print("[IDLE]");
	    con_set_color(15, 15);
	    con_print("\n");
	    con_set_color(0, 15);
	    melody_pending = melody_rand1;
	    return;
    }
	

    {
        const char *arg = shell_arg_after(cmd, "ls2");
        if (arg) { shell_cmd_ls(&g_vol1, &g_nav1, arg, "ikincil disk", 1); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "ls");
        if (arg) { shell_cmd_ls(&g_vol0, &g_nav0, arg, "birincil disk", 0); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "cat2");
        if (arg) { shell_cmd_cat(&g_vol1, &g_nav1, arg, 1); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "cat");
        if (arg) { shell_cmd_cat(&g_vol0, &g_nav0, arg, 0); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "write2");
        if (arg) { shell_cmd_write(&g_vol1, &g_nav1, arg, 1); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "write");
        if (arg) { shell_cmd_write(&g_vol0, &g_nav0, arg, 0); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "rm2");
        if (arg) { shell_cmd_rm(&g_vol1, &g_nav1, arg, 1); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "rm");
        if (arg) { shell_cmd_rm(&g_vol0, &g_nav0, arg, 0); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "mov");
        if (arg) { shell_cmd_xfer(arg, 1); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "cpy");
        if (arg) { shell_cmd_xfer(arg, 0); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "cd2");
        if (arg) { shell_cmd_cd(&g_vol1, &g_nav1, arg, 1); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "cd");
        if (arg) { shell_cmd_cd(&g_vol0, &g_nav0, arg, 0); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "mkdir2");
        if (arg) { shell_cmd_mkdir(&g_vol1, &g_nav1, arg); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "mkdir");
        if (arg) { shell_cmd_mkdir(&g_vol0, &g_nav0, arg); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "exec");
        if (arg) { shell_cmd_exec(&g_vol0, arg); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "exec2");
        if (arg) { shell_cmd_exec(&g_vol1, arg); return; }
    }


    {
        const char *arg = shell_arg_after(cmd, "wav_play2");
        if (arg) { shell_cmd_wav_play(&g_vol1, &g_nav1, arg, 1); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "wav_play");
        if (arg) { shell_cmd_wav_play(&g_vol0, &g_nav0, arg, 0); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "ac97");
        if (arg) { shell_cmd_ac97(arg); return; }
    }

    {
        const char *arg = shell_arg_after(cmd, "irig");
        if (arg) { shell_cmd_irig(arg); return; }
    }


    if (strcmp(cmd, "uptime") == 0) {
        uint64_t ticks = pit_get_ticks();
        uint64_t secs = ticks / 1000;
        uint64_t mins = secs / 60;
        uint64_t hrs = mins / 60;
        con_set_color(11, 15);
        con_print("Uptime: ");
        con_print_dec(hrs); con_print("s ");
        con_print_dec(mins % 60); con_print("d ");
        con_print_dec(secs % 60); con_print("s\n");
        con_set_color(0, 15);
        return;
    }


    if (strcmp(cmd, "reboot") == 0) {
        cli();

        outb(0x70, 0x8F);
        outb(0x71, 0x00);

        outb(0x92, inb(0x92) | 1);
        for (;;) __asm__ volatile ("hlt");
    }


    con_set_color(12, 15);
    con_print("[ERROR]: Unknown Command.'");
    con_print(cmd);
    con_print("'");
    con_print("\n");
    con_set_color(0, 15);
}



static void shell_idx_to_colrow(uint32_t idx, uint32_t *col, uint32_t *row) {
    uint32_t cols = con_cols();
    uint32_t total = shell_start_col + idx;
    *col = total % cols;
    *row = shell_start_row + total / cols;
}


static void shell_render_cell(uint32_t idx) {
    uint32_t col, row;
    shell_idx_to_colrow(idx, &col, &row);

    char c = (idx < shell_len) ? shell_buf[idx] : ' ';
    uint8_t fg, bg;

    if (idx == shell_cursor_idx) {


        bg = shell_cursor_blink_on ? COL_CURSOR_BLACK : COL_CURSOR_YELLOW;
        fg = shell_cursor_blink_on ? 15 : 0;
    } else {
        fg = shell_fg;
        bg = shell_bg;
    }

    con_render_cell(col, row, c, fg, bg);
}


static void shell_redraw_range(uint32_t from_idx, uint32_t to_idx) {
    for (uint32_t i = from_idx; i <= to_idx; i++) {
        shell_render_cell(i);
    }
}


static void shell_set_cursor(uint32_t new_idx) {
    if (new_idx > shell_len) new_idx = shell_len;
    if (new_idx == shell_cursor_idx) return;

    uint32_t old_idx = shell_cursor_idx;
    shell_cursor_idx = new_idx;

    shell_render_cell(old_idx);
    shell_render_cell(new_idx);
}


static void shell_cursor_blink_pump(void) {
    if (g_app_win >= 0) return;
    uint64_t now = pit_get_ticks();
    if (now - shell_last_blink_tick < SHELL_CURSOR_BLINK_MS) return;

    shell_last_blink_tick = now;
    shell_cursor_blink_on = !shell_cursor_blink_on;
    shell_render_cell(shell_cursor_idx);
}


static void shell_handle_click(int32_t px, int32_t py) {
    if (px < 0 || py < 0) return;

    shell_window_t *w = &g_win[g_active_win];
    int32_t vp_px_x0 = (int32_t)(w->vp_col0 * SHELL_FONT_W);
    int32_t vp_px_y0 = (int32_t)(w->vp_row0 * SHELL_FONT_H);

    int32_t rel_px = px - vp_px_x0;
    int32_t rel_py = py - vp_px_y0;
    if (rel_px < 0 || rel_py < 0) return;

    uint32_t col = (uint32_t)rel_px / SHELL_FONT_W;
    uint32_t row = (uint32_t)rel_py / SHELL_FONT_H;
    uint32_t cols = con_cols();

    if (row < shell_start_row) return;

    uint32_t rel_row = row - shell_start_row;
    int64_t total = (int64_t)rel_row * (int64_t)cols +
                     (int64_t)col - (int64_t)shell_start_col;

    if (total < 0 || (uint32_t)total > shell_len) return;

    shell_set_cursor((uint32_t)total);
}


static int window_point_in_rect(int idx, int32_t x, int32_t y) {
    shell_window_t *w = &g_win[idx];
    return x >= w->x0 && x < w->x1 && y >= w->y0 && y < w->y1;
}

static int window_point_in_close(int idx, int32_t x, int32_t y) {
    shell_window_t *w = &g_win[idx];
    return x >= w->close_x && x < w->close_x + WIN_CLOSE_W &&
           y >= w->close_y && y < w->close_y + WIN_CLOSE_H;
}

static void on_mouse_event(int32_t x, int32_t y, uint8_t buttons_state) {
    button_handle_mouse(x, y, buttons_state);

    static uint8_t prev_buttons = 0;
    int left_now = (buttons_state & MOUSE_BTN_LEFT) != 0;
    int left_prev = (prev_buttons & MOUSE_BTN_LEFT) != 0;

    if (left_now && !left_prev &&
        !splash_active && !hud_suppressed && !demo_tasks_running && g_app_win < 0) {


        for (int i = 0; i < WIN_COUNT; i++) {
            if (!g_win[i].open) continue;
            if (window_point_in_close(i, x, y)) {
                window_close(i);
                prev_buttons = buttons_state;
                return;
            }
        }


        for (int i = 0; i < WIN_COUNT; i++) {
            if (!g_win[i].open) continue;
            if (window_point_in_rect(i, x, y)) {
                if (i != g_active_win) window_activate(i);
                shell_handle_click(x, y);
                break;
            }
        }
    }

    prev_buttons = buttons_state;
}


static void window_setup_geometry(int idx, int32_t x0, int32_t y0, int32_t x1, int32_t y1) {
    shell_window_t *w = &g_win[idx];
    w->x0 = x0; w->y0 = y0; w->x1 = x1; w->y1 = y1;

    int32_t inner_x0 = x0 + WIN_SIDE_BORDER;
    int32_t inner_y0 = y0 + WIN_TOP_BORDER;
    int32_t inner_x1 = x1 - WIN_SIDE_BORDER;
    int32_t inner_y1 = y1 - WIN_SIDE_BORDER;
    int32_t content_y0 = inner_y0 + WIN_MARQUEE_H;

    uint32_t vc0 = (uint32_t)((inner_x0 + SHELL_FONT_W - 1) / SHELL_FONT_W);
    int32_t vpx0 = (int32_t)(vc0 * SHELL_FONT_W);
    uint32_t vcols = (uint32_t)((inner_x1 - vpx0) / SHELL_FONT_W);

    uint32_t vr0 = (uint32_t)((content_y0 + SHELL_FONT_H - 1) / SHELL_FONT_H);
    int32_t vpy0 = (int32_t)(vr0 * SHELL_FONT_H);
    uint32_t vrows = (uint32_t)((inner_y1 - vpy0) / SHELL_FONT_H);

    w->vp_col0 = vc0; w->vp_row0 = vr0;
    w->vp_cols = vcols; w->vp_rows = vrows;

    w->close_x = x1 - WIN_OUTER_BLACK - WIN_CLOSE_MARGIN - WIN_CLOSE_W;
    w->close_y = y0 + WIN_OUTER_BLACK + WIN_CLOSE_MARGIN;
}


static void window_draw_close_button(shell_window_t *w) {
    int32_t bx = w->close_x, by = w->close_y;

    fb_fill_rect((uint32_t)bx, (uint32_t)by, WIN_CLOSE_W, WIN_CLOSE_H, COL_CLOSE_FACE);
    fb_fill_rect((uint32_t)bx, (uint32_t)by, WIN_CLOSE_W, 1, 0);
    fb_fill_rect((uint32_t)bx, (uint32_t)(by + WIN_CLOSE_H - 1), WIN_CLOSE_W, 1, 0);
    fb_fill_rect((uint32_t)bx, (uint32_t)by, 1, WIN_CLOSE_H, 0);
    fb_fill_rect((uint32_t)(bx + WIN_CLOSE_W - 1), (uint32_t)by, 1, WIN_CLOSE_H, 0);

    const uint8_t *glyph = font_get('X');
    int32_t gx = bx + (WIN_CLOSE_W - 8) / 2;
    int32_t gy = by + (WIN_CLOSE_H - 8) / 2;
    for (int32_t yy = 0; yy < 8; yy++) {
        uint8_t bits = glyph[yy];
        for (int32_t xx = 0; xx < 8; xx++) {
            if (bits & (1 << xx))
                fb_put_pixel((uint32_t)(gx + xx), (uint32_t)(gy + yy), 0);
        }
    }
}

static void window_draw_border(shell_window_t *w, uint8_t frame_color) {
    int32_t x0 = w->x0, y0 = w->y0, x1 = w->x1, y1 = w->y1;
    uint32_t width = (uint32_t)(x1 - x0);
    uint32_t height = (uint32_t)(y1 - y0);


    fb_fill_rect((uint32_t)x0, (uint32_t)y0, width, WIN_OUTER_BLACK, COL_FRAME_BLACK);
    fb_fill_rect((uint32_t)x0, (uint32_t)(y1 - WIN_OUTER_BLACK), width, WIN_OUTER_BLACK, COL_FRAME_BLACK);
    fb_fill_rect((uint32_t)x0, (uint32_t)y0, WIN_OUTER_BLACK, height, COL_FRAME_BLACK);
    fb_fill_rect((uint32_t)(x1 - WIN_OUTER_BLACK), (uint32_t)y0, WIN_OUTER_BLACK, height, COL_FRAME_BLACK);


    int32_t fx0 = x0 + WIN_OUTER_BLACK, fy0 = y0 + WIN_OUTER_BLACK;
    int32_t fx1 = x1 - WIN_OUTER_BLACK, fy1 = y1 - WIN_OUTER_BLACK;
    uint32_t fw = (uint32_t)(fx1 - fx0);

    fb_fill_rect((uint32_t)fx0, (uint32_t)fy0, fw, WIN_TOP_BORDER - WIN_OUTER_BLACK, frame_color);
    fb_fill_rect((uint32_t)fx0, (uint32_t)(fy1 - WIN_FRAME_THICK), fw, WIN_FRAME_THICK, frame_color);

    int32_t side_y0 = fy0 + (WIN_TOP_BORDER - WIN_OUTER_BLACK);
    int32_t side_h = (fy1 - WIN_FRAME_THICK) - side_y0;
    if (side_h > 0) {
        fb_fill_rect((uint32_t)fx0, (uint32_t)side_y0, WIN_FRAME_THICK, (uint32_t)side_h, frame_color);
        fb_fill_rect((uint32_t)(fx1 - WIN_FRAME_THICK), (uint32_t)side_y0, WIN_FRAME_THICK, (uint32_t)side_h, frame_color);
    }
}

static void window_draw_frame(int idx) {
    shell_window_t *w = &g_win[idx];
    if (!w->open) return;
    uint8_t col = (idx == g_active_win) ? COL_FRAME_ACTIVE : COL_FRAME_INACTIVE;
    window_draw_border(w, col);
    window_draw_close_button(w);
}


static void build_prompt_string(char *out, int cap) {
    if (g_nav0.depth == 0) {
        strncpy(out, "C:/SignumOS/:", cap - 1);
        out[cap - 1] = '\0';
        return;
    }

    int p = 0;
    const char *dots = "...";
    while (dots[p] && p < cap - 1) { out[p] = dots[p]; p++; }

    const char *name = g_nav0.name_stack[g_nav0.depth];
    int ni = 0;
    while (name[ni] && p < cap - 1) out[p++] = name[ni++];

    if (p < cap - 1) out[p++] = '/';
    if (p < cap - 1) out[p++] = ':';
    out[p] = '\0';
}

static void window_print_prompt(int idx) {
    shell_window_t *w = &g_win[idx];

    con_set_viewport(w->vp_col0, w->vp_row0, w->vp_cols, w->vp_rows);
    con_set_color(15, 9);
    char promptbuf[40];
    build_prompt_string(promptbuf, sizeof(promptbuf));
    con_print(promptbuf);
    con_set_color(0, 15);

    uint32_t col, row;
    con_get_cursor(&col, &row);
    w->start_col = col;
    w->start_row = row;
    w->cur_col = col;
    w->cur_row = row;
    w->len = 0;
    w->cursor_idx = 0;
}


static void shell_save_active_state(void) {
    shell_window_t *w = &g_win[g_active_win];
    uint32_t col, row;
    con_get_cursor(&col, &row);
    w->cur_col = col;
    w->cur_row = row;

    if (shell_len > 0) memcpy(w->buf, shell_buf, shell_len);
    w->len = shell_len;
    w->cursor_idx = shell_cursor_idx;
    w->start_col = shell_start_col;
    w->start_row = shell_start_row;
}

static void shell_load_window_state(int idx) {
    shell_window_t *w = &g_win[idx];

    con_set_viewport(w->vp_col0, w->vp_row0, w->vp_cols, w->vp_rows);
    con_set_color(0, 15);
    con_set_cursor(w->cur_col, w->cur_row);

    if (w->len > 0) memcpy(shell_buf, w->buf, w->len);
    shell_len = w->len;
    shell_cursor_idx = w->cursor_idx;
    shell_start_col = w->start_col;
    shell_start_row = w->start_row;

    shell_cursor_blink_on = 0;
    shell_last_blink_tick = pit_get_ticks();
    shell_render_cell(shell_cursor_idx);
}


static void window_activate(int idx) {
    if (idx == g_active_win || !g_win[idx].open) return;

    shell_save_active_state();

    int old = g_active_win;
    g_active_win = idx;

    if (g_win[old].open && g_win[old].marquee_id >= 0)
        marquee_set_paused(g_win[old].marquee_id, 1);
    if (g_win[idx].marquee_id >= 0)
        marquee_set_paused(g_win[idx].marquee_id, 0);

    shell_load_window_state(idx);

    window_draw_frame(old);
    window_draw_frame(idx);
}

static void window_close(int idx) {
    shell_window_t *w = &g_win[idx];
    if (!w->open) return;


    int other = 1 - idx;
    if (!g_win[other].open) return;

    if (w->marquee_id >= 0) {
        marquee_destroy(w->marquee_id);
        w->marquee_id = -1;
    }
    w->open = 0;

    fb_fill_rect((uint32_t)w->x0, (uint32_t)w->y0,
                (uint32_t)(w->x1 - w->x0), (uint32_t)(w->y1 - w->y0),
                COL_DESKTOP_GREEN);

    if (idx == g_active_win) {
        g_active_win = other;
        if (g_win[other].marquee_id >= 0)
            marquee_set_paused(g_win[other].marquee_id, 0);
        shell_load_window_state(other);
        window_draw_frame(other);
    }
}



int kernel_win_claim(int side, tkos_win_t *out) {
    if (!out || side < 0 || side >= WIN_COUNT) return -1;
    if (splash_active || hud_suppressed || demo_tasks_running || g_app_win >= 0) return -1;
    shell_window_t *w = &g_win[side];
    if (!w->open) return -1;
    int other = 1 - side;

    shell_save_active_state();

    g_app_was_active = (g_active_win == side);
    if (g_app_was_active && g_win[other].open) g_active_win = other;

    if (w->marquee_id >= 0) {
        marquee_destroy(w->marquee_id);
        w->marquee_id = -1;
    }


    int32_t ix0 = w->x0 + WIN_SIDE_BORDER, iy0 = w->y0 + WIN_TOP_BORDER;
    int32_t ix1 = w->x1 - WIN_SIDE_BORDER, iy1 = w->y1 - WIN_SIDE_BORDER;
    if (ix1 > ix0 && iy1 > iy0)
        fb_fill_rect((uint32_t)ix0, (uint32_t)iy0, (uint32_t)(ix1 - ix0), (uint32_t)(iy1 - iy0), 15);

    g_app_win = side;


    if (g_win[other].open && g_win[other].marquee_id >= 0)
        marquee_set_paused(g_win[other].marquee_id, 0);

    window_draw_border(&g_win[side], COL_FRAME_ACTIVE);
    window_draw_close_button(&g_win[side]);
    if (g_win[other].open) window_draw_frame(other);

    con_reset_viewport();
    con_set_color(0, 15);

    out->mx = (int32_t)(w->vp_col0 * SHELL_FONT_W);
    out->my = w->y0 + WIN_TOP_BORDER;
    out->mw = (int32_t)(w->vp_cols * SHELL_FONT_W);
    out->mh = WIN_MARQUEE_H;
    out->col0 = w->vp_col0;
    out->row0 = w->vp_row0;
    out->cols = w->vp_cols;
    out->rows = w->vp_rows;
    return 0;
}

void kernel_win_release(void) {
    if (g_app_win < 0) return;
    int i = g_app_win;
    shell_window_t *w = &g_win[i];
    g_app_win = -1;

    if (g_app_was_active || !g_win[1 - i].open) g_active_win = i;


    int32_t ix0 = w->x0 + WIN_SIDE_BORDER, iy0 = w->y0 + WIN_TOP_BORDER;
    int32_t ix1 = w->x1 - WIN_SIDE_BORDER, iy1 = w->y1 - WIN_SIDE_BORDER;
    if (ix1 > ix0 && iy1 > iy0)
        fb_fill_rect((uint32_t)ix0, (uint32_t)iy0, (uint32_t)(ix1 - ix0), (uint32_t)(iy1 - iy0), 15);

    con_set_viewport(w->vp_col0, w->vp_row0, w->vp_cols, w->vp_rows);
    con_set_color(0, 15);
    con_clear();

    w->marquee_id = marquee_create(
        (int32_t)(w->vp_col0 * SHELL_FONT_W),
        w->y0 + WIN_TOP_BORDER,
        (int32_t)(w->vp_cols * SHELL_FONT_W),
        WIN_MARQUEE_H,
        " SignumOS v1.1.48 ", 15, 1, 8);
    window_print_prompt(i);

    for (int k = 0; k < WIN_COUNT; k++) {
        if (g_win[k].open && g_win[k].marquee_id >= 0)
            marquee_set_paused(g_win[k].marquee_id, k != g_active_win);
    }
    window_draw_frame(0);
    window_draw_frame(1);

    shell_load_window_state(g_active_win);
}


static void desktop_init(void) {

    g_app_win = -1;


    marquee_destroy_all();


    con_cursor_reset();

    for (int i = 0; i < WIN_COUNT; i++) {
        if (g_win[i].marquee_id >= 0) {
            marquee_destroy(g_win[i].marquee_id);
            g_win[i].marquee_id = -1;
        }
    }

    con_reset_viewport();
    fb_fill(COL_DESKTOP_GREEN);

    g_active_win = 0;

    int32_t w_full = (int32_t)fb_width();
    int32_t h_full = (int32_t)fb_height();
    int32_t mid = w_full / 2;

    window_setup_geometry(0, 0, 0, mid, h_full);
    window_setup_geometry(1, mid, 0, w_full, h_full);

    for (int i = 0; i < WIN_COUNT; i++) {
        g_win[i].open = 1;

        con_set_viewport(g_win[i].vp_col0, g_win[i].vp_row0,
                         g_win[i].vp_cols, g_win[i].vp_rows);
        con_set_color(0, 15);
        con_clear();

        window_draw_frame(i);

        g_win[i].marquee_id = marquee_create(
            (int32_t)(g_win[i].vp_col0 * SHELL_FONT_W),
            g_win[i].y0 + WIN_TOP_BORDER,
            (int32_t)(g_win[i].vp_cols * SHELL_FONT_W),
            WIN_MARQUEE_H,
            " SignumOS v1.1.48 ", 15, 1, 8);
        marquee_set_paused(g_win[i].marquee_id, i != g_active_win);

        window_print_prompt(i);
    }

    shell_load_window_state(g_active_win);

    mouse_show_cursor();
    keyboard_set_callback(shell_key_handler);
}


static void shell_prompt(void) {
    con_set_color(15, 9);
    char promptbuf[40];
    build_prompt_string(promptbuf, sizeof(promptbuf));
    con_print(promptbuf);
    con_set_color(0, 15);


    con_get_cursor(&shell_start_col, &shell_start_row);
    shell_len = 0;
    shell_cursor_idx = 0;
    shell_cursor_blink_on = 0;
    shell_last_blink_tick = pit_get_ticks();

    shell_render_cell(0);
}

static void shell_key_handler(char c) {
    if (g_app_win >= 0) return;


    if ((uint8_t)c >= SHELL_NAV_KEY_FIRST && (uint8_t)c <= SHELL_NAV_KEY_LAST) return;


    if (c == 0x1B && wav_playing()) {
        wav_stop();
        return;
    }

    if (c == '\n') {


        uint32_t end_col, end_row;
        shell_idx_to_colrow(shell_len, &end_col, &end_row);
        con_set_cursor(end_col, end_row);
        con_putchar('\n');

        shell_buf[shell_len] = '\0';
        if (shell_len > 0) {
            shell_exec(shell_buf);
        }
        shell_prompt();
    } else if (c == '\b') {


        if (shell_cursor_idx > 0) {
            uint32_t old_len = shell_len;
            uint32_t remove_idx = shell_cursor_idx - 1;

            memmove(&shell_buf[remove_idx], &shell_buf[remove_idx + 1],
                    shell_len - remove_idx - 1);

            shell_len--;
            shell_cursor_idx = remove_idx;
            shell_redraw_range(remove_idx, old_len);
        }
    } else {


        if (shell_len < SHELL_BUF_SIZE - 1) {
            uint32_t insert_idx = shell_cursor_idx;

            memmove(&shell_buf[insert_idx + 1], &shell_buf[insert_idx],
                    shell_len - insert_idx);

            shell_buf[insert_idx] = c;
            shell_len++;
            shell_cursor_idx = insert_idx + 1;
            shell_redraw_range(insert_idx, shell_len);
        }
    }
}

#define DEMO_TASK_COUNT 3

static volatile int demo_tasks_running = 0;
static task_t *demo_task_handles[DEMO_TASK_COUNT];

static void demo_task_1(void) {
    uint64_t counter = 0;
    char buf[32];
    while (demo_tasks_running) {
        counter++;
        con_print_at(2, g_demo_row_base, "Task1: ", 12, 15);
        utoa(counter, buf, 10);
        con_print_at(9, g_demo_row_base, " ", 12, 15);
        con_print_at(9, g_demo_row_base, buf, 12, 15);
        task_yield();
    }
    task_kill(sched_get_current());
    for (;;) task_yield();
}

static void demo_task_2(void) {
    uint64_t counter = 0;
    char buf[32];
    while (demo_tasks_running) {
        counter++;
        con_print_at(2, g_demo_row_base + 1, "Task2: ", 10, 15);
        utoa(counter, buf, 10);
        con_print_at(9, g_demo_row_base + 1, " ", 10, 15);
        con_print_at(9, g_demo_row_base + 1, buf, 10, 15);
        task_yield();
    }
    task_kill(sched_get_current());
    for (;;) task_yield();
}

static void demo_task_3(void) {
    uint64_t counter = 0;
    char buf[32];
    while (demo_tasks_running) {
        counter++;
        con_print_at(2, g_demo_row_base + 2, "Task3: ", 9, 15);
        utoa(counter, buf, 10);
        con_print_at(9, g_demo_row_base + 2, " ", 9, 15);
        con_print_at(9, g_demo_row_base + 2, buf, 9, 15);
        task_yield();
    }
    task_kill(sched_get_current());
    for (;;) task_yield();
}

static volatile int demo_stop_requested = 0;

static void demo_stop_key_handler(char c) {
    (void)c;

    demo_stop_requested = 1;
}

static void multitask_start(void) {
    if (demo_tasks_running) {
        con_set_color(14, 15);
        con_print("The multitasking demo is already working.\n");
        con_set_color(0, 15);
        return;
    }

    demo_tasks_running = 1;
    demo_stop_requested = 0;

    g_demo_row_base = (con_rows() > 4) ? con_rows() - 4 : 0;

    demo_task_handles[0] = task_create("DemoTask1", demo_task_1, 0);
    demo_task_handles[1] = task_create("DemoTask2", demo_task_2, 0);
    demo_task_handles[2] = task_create("DemoTask3", demo_task_3, 0);

    int ok = 1;
    for (int i = 0; i < DEMO_TASK_COUNT; i++) {
        if (!demo_task_handles[i]) { ok = 0; continue; }
        sched_add(demo_task_handles[i]);
    }

    if (!ok) {
        con_set_color(12, 15);
        con_print("[ERROR]: Some tasks could not be created.\n");
        con_set_color(0, 15);
        demo_tasks_running = 0;
        return;
    }

    con_set_color(10, 15);
    con_print("Multitask demo is started; Press A Key To Terminate...\n");
    con_set_color(0, 15);

    keyboard_set_callback(demo_stop_key_handler);
}

static void multitask_pump(void) {
    if (!demo_tasks_running) return;

    if (demo_stop_requested) {



        demo_tasks_running = 0;
        for (int i = 0; i < 8; i++) {
            task_yield();
        }


        keyboard_set_callback(shell_key_handler);

        con_set_color(10, 15);
        con_print("\nMultitask demo is terminated.\n");
        con_set_color(0, 15);
        shell_prompt();
        return;
    }



    task_yield();
}

static void multitask_stop(void) {
    con_set_color(14, 15);
    con_print("You can pause the multitasking demo while it's running by pressing any key.\n");
    con_set_color(0, 15);
}

#define SYSCMD_MAX 128
#define SYSCMD_TYPE_MS 30
#define SYSCMD_START_MS 30
#define SYSCMD_WAIT_MS 5000

enum { SCS_IDLE = 0, SCS_START, SCS_TYPING, SCS_EXEC, SCS_WAIT_JOB, SCS_WAIT, SCS_RELAUNCH };
enum { SCC_NONE = 0, SCC_BG, SCC_FG, SCC_EXEC, SCC_FG_AUDIO };
#define SYSCMD_AUDIO_GRACE_MS 300

static volatile int sc_state = SCS_IDLE;
static int sc_class = SCC_NONE;
static char sc_cmd[SYSCMD_MAX];
static uint32_t sc_len = 0, sc_pos = 0;
static char sc_ret_name[TASK_NAME_LEN];
static int sc_ret_drive = 0;
static uint64_t sc_next_tick = 0;

static const char *const sc_bg_words[] = {
    "alloc", "free", "write", "write2", "rm", "rm2", "mkdir", "mkdir2", "mov", "cpy", 0
};
static const char *const sc_fg_words[] = {
    "help", "mem", "heap", "tasks", "play", "ls", "ls2", "cat", "cat2", "cd", "cd2", 0
};
static const char *const sc_exec_words[] = { "exec", "exec2", 0 };

static int sc_word_in(const char *word, const char *const *list) {
    for (int i = 0; list[i]; i++)
        if (strcmp(word, list[i]) == 0) return 1;
    return 0;
}



static int sc_classify(const char *buf, const char *word, int wl) {
    const char *arg = buf + wl;
    while (*arg == ' ') arg++;

    if (sc_word_in(word, sc_bg_words)) return SCC_BG;
    if (sc_word_in(word, sc_fg_words)) return SCC_FG;
    if (sc_word_in(word, sc_exec_words)) return SCC_EXEC;

    if (strcmp(word, "wav_play") == 0 || strcmp(word, "wav_play2") == 0)
        return arg[0] ? SCC_FG_AUDIO : SCC_NONE;

    if (strcmp(word, "irig") == 0) {
        if (strcmp(arg, "live") == 0) return SCC_EXEC;
        if (strcmp(arg, "stop") == 0) return SCC_BG;
        if (strcmp(arg, "status") == 0 || strcmp(arg, "test") == 0) return SCC_FG;
        if (arg[0] == '\0' || (arg[0] >= '0' && arg[0] <= '9')) return SCC_FG_AUDIO;
        return SCC_NONE;
    }

    if (strcmp(word, "ac97") == 0) {
        if (arg[0] == '\0') return SCC_FG;
        if (strncmp(arg, "vol", 3) == 0 || strncmp(arg, "tone", 4) == 0) return SCC_BG;
        return SCC_NONE;
    }
    return SCC_NONE;
}

static void syscmd_swallow_key(char c) { (void)c; }

int kernel_syscmd(const char *cmd) {
    char buf[SYSCMD_MAX];
    char word[12];
    int n = 0, wl = 0, cls;

    if (!cmd) return -1;


    while (*cmd == ' ') cmd++;
    while (*cmd) {
        uint8_t ch = (uint8_t)*cmd;
        if (ch < 0x20 || ch == 0x7F) return -1;
        if (n >= SYSCMD_MAX - 1) return -1;
        buf[n++] = *cmd++;
    }
    while (n > 0 && buf[n - 1] == ' ') n--;
    buf[n] = '\0';
    if (n == 0) return -1;

    while (buf[wl] && buf[wl] != ' ') {
        if (wl >= (int)sizeof(word) - 1) return -1;
        word[wl] = buf[wl];
        wl++;
    }
    word[wl] = '\0';

    cls = sc_classify(buf, word, wl);
    if (cls == SCC_NONE) return -1;

    if (sc_state != SCS_IDLE) return -1;


    if (cls == SCC_BG) {
        con_mute(1);
        shell_exec(buf);
        con_mute(0);
        return 0;
    }


    if (cls == SCC_EXEC && (strcmp(word, "exec") == 0 || strcmp(word, "exec2") == 0)) {
        fat16_volume_t *vol = (strcmp(word, "exec2") == 0) ? &g_vol1 : &g_vol0;
        const char *arg = buf + wl;
        while (*arg == ' ') arg++;
        fat16_dirent_t d;
        if (!arg[0] || !vol->mounted || !fat16_find_in_root(vol, arg, &d) ||
            (d.attr & FAT_ATTR_DIRECTORY))
            return -1;
    }

    task_t *cur = sched_get_current();

    sc_class = cls;
    memcpy(sc_cmd, buf, (size_t)n + 1);
    sc_len = (uint32_t)n;
    sc_pos = 0;
    sc_ret_name[0] = '\0';
    sc_ret_drive = 0;
    if ((cls == SCC_FG || cls == SCC_FG_AUDIO) && cur && cur->image_base) {
        strncpy(sc_ret_name, cur->task_name, TASK_NAME_LEN - 1);
        sc_ret_name[TASK_NAME_LEN - 1] = '\0';
        sc_ret_drive = (int)cur->user_data;
    }



    kernel_win_release();
    keyboard_focus_release();
    pcspk_stop();

    sc_next_tick = pit_get_ticks() + SYSCMD_START_MS;
    sc_state = SCS_START;

    task_kill(cur);
    for (;;) task_yield();
}


static void syscmd_pump(void) {
    if (sc_state == SCS_IDLE) return;

    uint64_t now = pit_get_ticks();

    switch (sc_state) {
    case SCS_START:
        if (now < sc_next_tick) return;
        if (hud_suppressed || splash_active) {
            splash_active = 0;
            marquee_resume();
            kernel_hud_show();
        }
        con_set_color(0, 15);
        keyboard_set_callback(syscmd_swallow_key);
        sc_pos = 0;
        sc_next_tick = now;
        sc_state = SCS_TYPING;
        break;

    case SCS_TYPING:
        if (now < sc_next_tick) return;
        if (sc_pos < sc_len) {
            shell_key_handler(sc_cmd[sc_pos++]);
            sc_next_tick = now + ((sc_class == SCC_FG || sc_class == SCC_FG_AUDIO) ? SYSCMD_TYPE_MS : 0);
        } else {
            sc_state = SCS_EXEC;
        }
        break;

    case SCS_EXEC:

        keyboard_set_callback(shell_key_handler);
        shell_key_handler('\n');
        if (sc_class == SCC_FG_AUDIO) sc_next_tick = now + SYSCMD_AUDIO_GRACE_MS;
        sc_state = (sc_class == SCC_EXEC) ? SCS_IDLE : SCS_WAIT_JOB;
        break;

    case SCS_WAIT_JOB:
        if (sc_class == SCC_FG_AUDIO) {
            if (now < sc_next_tick) return;
            if (audio_busy_now() || wav_playing()) return;
            sc_state = SCS_RELAUNCH;
            break;
        }
        if (melody_pending || melody_playing) return;
        sc_next_tick = now + SYSCMD_WAIT_MS;
        sc_state = SCS_WAIT;
        break;

    case SCS_WAIT:
        if (now < sc_next_tick) return;
        sc_state = SCS_RELAUNCH;
        break;

    case SCS_RELAUNCH:
        sc_state = SCS_IDLE;
        if (sc_ret_name[0]) {
            fat16_volume_t *vol = sc_ret_drive ? &g_vol1 : &g_vol0;
            con_mute(1);
            shell_cmd_exec(vol, sc_ret_name);
            con_mute(0);
        }
        break;

    default:
        sc_state = SCS_IDLE;
        break;
    }
}


void kernel_main(void) {

    if (!fb_init()) {

        for (;;) __asm__ volatile ("hlt");
    }


    set_palette();


    con_init(0, 15);
    con_clear();




    alloc_init();

    kheap_init();




    pic_init();




    idt_init();

    idt_set_handler(I_KEYBOARD, kbd_irq_handler);
    pic_unmask_irq(IRQ_KEYBOARD);

    idt_set_handler(I_MOUSE, mouse_handler);
    mouse_init();
    pic_unmask_irq(IRQ_MOUSE);




    mouse_set_callback(on_mouse_event);

    pit_init();




    sched_init();




    fat16_init(ATA_DRIVE_MASTER, &g_vol0);
    fat16_init(ATA_DRIVE_SLAVE, &g_vol1);




    keyboard_set_callback(shell_key_handler);




    sti();


    g_ac97_err = ac97_init();

    pcspk_play_melody(melody_boot);

    desktop_init();

    for (;;) {
        if (!splash_active && !hud_suppressed) {
            shell_cursor_blink_pump();
        }


        con_cursor_pump();


        syscmd_pump();


        live_pump();

        if (demo_tasks_running) {
            multitask_pump();
        } else if (melody_pending) {
            melody_pump();
        } else {
            __asm__ volatile ("hlt");
        }
    }
}
