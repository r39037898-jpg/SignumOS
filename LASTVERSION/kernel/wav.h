#pragma once
#include "types.h"
#include "fat16.h"

#define WAV_OK 0
#define WAV_ERR_NO_AUDIO -1
#define WAV_ERR_BUSY -2
#define WAV_ERR_READ -3
#define WAV_ERR_NOMEM -4
#define WAV_ERR_FORMAT -5
#define WAV_ERR_UNSUPPORTED -6
#define WAV_ERR_TOOBIG -7
#define WAV_ERR_TASK -8

#define WAV_MAX_BYTES (100u * 1024u * 1024u)

typedef struct {
    uint32_t rate;
    uint16_t channels;
    uint16_t bits;
    uint32_t frames;
} wav_info_t;



int wav_start(fat16_volume_t *vol, const fat16_dirent_t *entry, wav_info_t *info);


void wav_stop(void);


int wav_playing(void);

const char *wav_strerror(int err);
