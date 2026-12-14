#pragma once
#include "types.h"

typedef void (*key_callback_t)(char c);

void keyboard_set_callback(key_callback_t cb);
void keyboard_handler();

int keyboard_focus_take(void);
void keyboard_focus_release(void);
int keyboard_getc_nonblock(void);
int keyboard_kbhit(void);
