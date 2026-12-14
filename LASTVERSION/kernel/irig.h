#pragma once
#include "types.h"

#define IRIG_ELEMENTS 100
#define IRIG_ZERO 0
#define IRIG_ONE 1
#define IRIG_MARK 2

#define IRIG_SEG_FRAMES 480

typedef struct {
    uint32_t year;
    uint32_t doy;
    uint32_t sod;
} irig_time_t;


void irig_time_from_rtc(uint64_t packed, irig_time_t *t);
void irig_time_add_second(irig_time_t *t);


void irig_encode(const irig_time_t *t, uint8_t el[IRIG_ELEMENTS]);
int irig_decode(const uint8_t el[IRIG_ELEMENTS], irig_time_t *t);



const int16_t *irig_segment(int type);


int irig_selftest(void);


#define IRIG_OK 0
#define IRIG_ERR_NO_AUDIO -1
#define IRIG_ERR_BUSY -2
#define IRIG_ERR_TASK -3


#define IRIG_FOREVER 0xFFFFFFFFu
int irig_start(uint32_t seconds);

int audio_tone_start(uint32_t ms);
void irig_stop(void);
int audio_busy_now(void);
uint32_t irig_frames_sent(void);

int audio_job_start(const char *name, void (*entry)(void));
void audio_job_end(void);
int audio_stop_requested(void);
