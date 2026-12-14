#include "keyboard.h"
#include "types.h"
#include "charset.h"

static inline uint8_t inb(uint16_t port) {
    uint8_t ret;
    __asm__ volatile ("inb %1, %0" : "=a"(ret) : "Nd"(port));
    return ret;
}

#define SC_ESCAPE 0x01
#define SC_BACKSPACE 0x0E
#define SC_ENTER 0x1C
#define SC_LCTRL 0x1D
#define SC_LSHIFT 0x2A
#define SC_RSHIFT 0x36
#define SC_LALT 0x38
#define SC_KP_SLASH 0x35

#define KBD_TABLE_SIZE 0x58

#define CTRL_KEY_3 0x1C
#define CTRL_KEY_4 0x1D
#define CTRL_KEY_5 0x1E




#define KBD_KEY_UP 0xB0
#define KBD_KEY_DOWN 0xB1
#define KBD_KEY_PGUP 0xB2
#define KBD_KEY_PGDN 0xB3
#define KBD_KEY_HOME 0xB4
#define KBD_KEY_END 0xB5

#define SC_KP_UP 0x48
#define SC_KP_DOWN 0x50
#define SC_KP_PGUP 0x49
#define SC_KP_PGDN 0x51
#define SC_KP_HOME 0x47
#define SC_KP_END 0x4F

static int shift_held = 0;
static int ctrl_held = 0;
static int alt_held = 0;
static int altgr_held = 0;
static int ext_prefix = 0;
static key_callback_t active_callback = 0;

#ifdef KBD_LAYOUT_US

static const char kmap_normal[KBD_TABLE_SIZE] = {
    [0x02]='1',[0x03]='2',[0x04]='3',[0x05]='4',[0x06]='5',[0x07]='6',
    [0x08]='7',[0x09]='8',[0x0A]='9',[0x0B]='0',[0x0C]='-',[0x0D]='=',
    [0x10]='q',[0x11]='w',[0x12]='e',[0x13]='r',[0x14]='t',[0x15]='y',
    [0x16]='u',[0x17]='i',[0x18]='o',[0x19]='p',[0x1A]='[',[0x1B]=']',
    [0x1E]='a',[0x1F]='s',[0x20]='d',[0x21]='f',[0x22]='g',[0x23]='h',
    [0x24]='j',[0x25]='k',[0x26]='l',[0x27]=';',[0x28]='\'',[0x29]='`',
    [0x2B]='\\',
    [0x2C]='z',[0x2D]='x',[0x2E]='c',[0x2F]='v',[0x30]='b',[0x31]='n',
    [0x32]='m',[0x33]=',',[0x34]='.',[0x35]='/',
    [0x37]='*',[0x39]=' ',[0x56]='\\',
};
static const char kmap_shift[KBD_TABLE_SIZE] = {
    [0x02]='!',[0x03]='@',[0x04]='#',[0x05]='$',[0x06]='%',[0x07]='^',
    [0x08]='&',[0x09]='*',[0x0A]='(',[0x0B]=')',[0x0C]='_',[0x0D]='+',
    [0x10]='Q',[0x11]='W',[0x12]='E',[0x13]='R',[0x14]='T',[0x15]='Y',
    [0x16]='U',[0x17]='I',[0x18]='O',[0x19]='P',[0x1A]='{',[0x1B]='}',
    [0x1E]='A',[0x1F]='S',[0x20]='D',[0x21]='F',[0x22]='G',[0x23]='H',
    [0x24]='J',[0x25]='K',[0x26]='L',[0x27]=':',[0x28]='"',[0x29]='~',
    [0x2B]='|',
    [0x2C]='Z',[0x2D]='X',[0x2E]='C',[0x2F]='V',[0x30]='B',[0x31]='N',
    [0x32]='M',[0x33]='<',[0x34]='>',[0x35]='?',
    [0x37]='*',[0x39]=' ',[0x56]='|',
};
static const char kmap_altgr[KBD_TABLE_SIZE] = { 0 };
#else

static const char kmap_normal[KBD_TABLE_SIZE] = {
    [0x02]='1',[0x03]='2',[0x04]='3',[0x05]='4',[0x06]='5',[0x07]='6',
    [0x08]='7',[0x09]='8',[0x0A]='9',[0x0B]='0',[0x0C]='*',[0x0D]='-',
    [0x10]='q',[0x11]='w',[0x12]='e',[0x13]='r',[0x14]='t',[0x15]='y',
    [0x16]='u',[0x17]=CH_I_DOTLESS_LO,[0x18]='o',[0x19]='p',
    [0x1A]=CH_G_BREVE_LO,[0x1B]=CH_U_UML_LO,
    [0x1E]='a',[0x1F]='s',[0x20]='d',[0x21]='f',[0x22]='g',[0x23]='h',
    [0x24]='j',[0x25]='k',[0x26]='l',
    [0x27]=CH_S_CED_LO,[0x28]='i',[0x29]='"',
    [0x2B]=',',
    [0x2C]='z',[0x2D]='x',[0x2E]='c',[0x2F]='v',[0x30]='b',[0x31]='n',
    [0x32]='m',[0x33]=CH_O_UML_LO,[0x34]=CH_C_CED_LO,[0x35]='.',
    [0x37]='*',[0x39]=' ',[0x56]='<',
};
static const char kmap_shift[KBD_TABLE_SIZE] = {
    [0x02]='!',[0x03]='\'',[0x04]='^',[0x05]='+',[0x06]='%',[0x07]='&',
    [0x08]='/',[0x09]='(',[0x0A]=')',[0x0B]='=',[0x0C]='?',[0x0D]='_',
    [0x10]='Q',[0x11]='W',[0x12]='E',[0x13]='R',[0x14]='T',[0x15]='Y',
    [0x16]='U',[0x17]='I',[0x18]='O',[0x19]='P',
    [0x1A]=CH_G_BREVE_UP,[0x1B]=CH_U_UML_UP,
    [0x1E]='A',[0x1F]='S',[0x20]='D',[0x21]='F',[0x22]='G',[0x23]='H',
    [0x24]='J',[0x25]='K',[0x26]='L',
    [0x27]=CH_S_CED_UP,[0x28]=CH_I_DOT_UP,[0x29]='e' ,
    [0x2B]=';',
    [0x2C]='Z',[0x2D]='X',[0x2E]='C',[0x2F]='V',[0x30]='B',[0x31]='N',
    [0x32]='M',[0x33]=CH_O_UML_UP,[0x34]=CH_C_CED_UP,[0x35]=':',
    [0x37]='*',[0x39]=' ',[0x56]='>',
};

static const char kmap_altgr[KBD_TABLE_SIZE] = {
    [0x02]='>',[0x04]='#',[0x05]='$',
    [0x08]='{',[0x09]='[',[0x0A]=']',[0x0B]='}',
    [0x0C]='\\',[0x0D]='|',
    [0x10]='@',[0x1B]='~',
    [0x29]='<',[0x2B]='`',[0x56]='|',
};
#endif

void keyboard_set_callback(key_callback_t cb) {
    active_callback = cb;
}

#define KBD_RING_SIZE 64
static char kbd_ring[KBD_RING_SIZE];
static uint32_t kbd_ring_head = 0;
static uint32_t kbd_ring_tail = 0;
static key_callback_t kbd_saved_callback = 0;
static int kbd_focus_active = 0;
static int kbd_pending_char = -1;

static void kbd_ring_push(char c) {
    uint32_t next = (kbd_ring_head + 1) % KBD_RING_SIZE;
    if (next == kbd_ring_tail) return;
    kbd_ring[kbd_ring_head] = c;
    kbd_ring_head = next;
}

static int kbd_ring_pop(void) {
    if (kbd_ring_tail == kbd_ring_head) return -1;
    char c = kbd_ring[kbd_ring_tail];
    kbd_ring_tail = (kbd_ring_tail + 1) % KBD_RING_SIZE;
    return (int)(uint8_t)c;
}


static void kbd_focus_capture_cb(char c) {
    kbd_ring_push(c);
}

int keyboard_focus_take(void) {
    if (kbd_focus_active) return 0;
    kbd_saved_callback = active_callback;
    active_callback = kbd_focus_capture_cb;
    kbd_ring_head = kbd_ring_tail = 0;
    kbd_pending_char = -1;
    kbd_focus_active = 1;
    return 1;
}

void keyboard_focus_release(void) {
    if (!kbd_focus_active) return;
    active_callback = kbd_saved_callback;
    kbd_saved_callback = 0;
    kbd_focus_active = 0;
    kbd_pending_char = -1;
}

int keyboard_getc_nonblock(void) {
    if (!kbd_focus_active) keyboard_focus_take();
    if (kbd_pending_char >= 0) {
        int c = kbd_pending_char;
        kbd_pending_char = -1;
        return c;
    }
    return kbd_ring_pop();
}

int keyboard_kbhit(void) {
    if (!kbd_focus_active) keyboard_focus_take();
    if (kbd_pending_char >= 0) return 1;
    kbd_pending_char = kbd_ring_pop();
    return kbd_pending_char >= 0;
}


static int altgr_active(void) {
    return altgr_held || (ctrl_held && alt_held);
}

static void kbd_emit(char c) {
    if (active_callback) active_callback(c);
}

void keyboard_handler() {
    uint8_t scancode = inb(0x60);


    if (scancode == 0xE0) {
        ext_prefix = 1;
        return;
    }

    int ext = ext_prefix;
    ext_prefix = 0;

    int released = (scancode & 0x80) != 0;
    uint8_t code = scancode & 0x7F;

    if (ext) {
        switch (code) {
        case SC_LALT: altgr_held = !released; return;
        case SC_LCTRL: ctrl_held = !released; return;
        case SC_LSHIFT:
        case SC_RSHIFT: return;
        }
        if (released) return;
        if (code == SC_ENTER) { kbd_emit('\n'); return; }
        if (code == SC_KP_SLASH) { kbd_emit('/'); return; }
        switch (code) {
        case SC_KP_UP: kbd_emit((char)KBD_KEY_UP); return;
        case SC_KP_DOWN: kbd_emit((char)KBD_KEY_DOWN); return;
        case SC_KP_PGUP: kbd_emit((char)KBD_KEY_PGUP); return;
        case SC_KP_PGDN: kbd_emit((char)KBD_KEY_PGDN); return;
        case SC_KP_HOME: kbd_emit((char)KBD_KEY_HOME); return;
        case SC_KP_END: kbd_emit((char)KBD_KEY_END); return;
        }
        return;
    }

    if (released) {
        if (code == SC_LSHIFT || code == SC_RSHIFT) shift_held = 0;
        else if (code == SC_LCTRL) ctrl_held = 0;
        else if (code == SC_LALT) alt_held = 0;
        return;
    }

    if (code == SC_LSHIFT || code == SC_RSHIFT) { shift_held = 1; return; }
    if (code == SC_LCTRL) { ctrl_held = 1; return; }
    if (code == SC_LALT) { alt_held = 1; return; }

    if (!active_callback) {
        return;
    }

    if (code == SC_ESCAPE) { active_callback('\x1B'); return; }
    if (code == SC_BACKSPACE) { active_callback('\b'); return; }
    if (code == SC_ENTER) { active_callback('\n'); return; }

    if (code >= KBD_TABLE_SIZE) return;

    int altgr = altgr_active();
    char c;
    if (altgr) c = kmap_altgr[code];
    else if (shift_held) c = kmap_shift[code];
    else c = kmap_normal[code];
    if (!c) return;
    if (ctrl_held && !altgr && (uint8_t)c >= 0x80) return;

    if (!altgr) {
        if (ctrl_held && c >= 'a' && c <= 'z') c = (char)(c - 'a' + 1);
        else if (ctrl_held && c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 1);
        else if (ctrl_held && c == '3') c = (char)CTRL_KEY_3;
        else if (ctrl_held && c == '4') c = (char)CTRL_KEY_4;
        else if (ctrl_held && c == '5') c = (char)CTRL_KEY_5;
    }
    active_callback(c);
}
