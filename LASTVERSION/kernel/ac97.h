#pragma once
#include "types.h"

#define AC97_RATE 48000

#define AC97_OK 0
#define AC97_ERR_NO_DEVICE -1
#define AC97_ERR_BAR -2
#define AC97_ERR_CODEC -3
#define AC97_ERR_NOMEM -4
#define AC97_ERR_RESET -5

int ac97_init(void);
int ac97_ready(void);
const char *ac97_strerror(int err);


void ac97_set_volume(uint8_t level);



void ac97_write(const int16_t *pcm, uint32_t frames);


void ac97_drain(void);


void ac97_stop(void);


void ac97_test_tone(uint32_t ms);
