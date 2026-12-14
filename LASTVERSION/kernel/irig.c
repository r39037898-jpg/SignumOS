#include "irig.h"
#include "types.h"

#ifndef IRIG_HOST_TEST
#include "ac97.h"
#include "task.h"
#include "sched.h"
#include "pit.h"
#endif

static const int16_t sine48[48] = {
    0, 1044, 2071, 3061, 4000, 4870, 5657, 6347, 6928, 7391, 7727, 7932,
    8000, 7932, 7727, 7391, 6928, 6347, 5657, 4870, 4000, 3061, 2071, 1044,
    0, -1044, -2071, -3061, -4000, -4870, -5657, -6347, -6928, -7391, -7727, -7932,
    -8000, -7932, -7727, -7391, -6928, -6347, -5657, -4870, -4000, -3061, -2071, -1044
};

#define AMP_HIGH 24000
#define AMP_LOW 7200

static int16_t seg[3][IRIG_SEG_FRAMES * 2];
static int seg_ready = 0;

static void build_segments(void) {
    static const uint8_t width_ms[3] = { 2, 5, 8 };
    for (int t = 0; t < 3; t++) {
        uint32_t hi = (uint32_t)width_ms[t] * 48;
        for (uint32_t i = 0; i < IRIG_SEG_FRAMES; i++) {
            int32_t amp = (i < hi) ? AMP_HIGH : AMP_LOW;
            int16_t v = (int16_t)((int32_t)sine48[i % 48] * amp / 8000);
            seg[t][i * 2] = v;
            seg[t][i * 2 + 1] = v;
        }
    }
    seg_ready = 1;
}

const int16_t *irig_segment(int type) {
    if (!seg_ready) build_segments();
    if (type < 0 || type > 2) type = IRIG_ZERO;
    return seg[type];
}




static int is_leap(uint32_t y) {
    return (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0);
}

static uint32_t days_in_year(uint32_t y) { return is_leap(y) ? 366 : 365; }

void irig_time_from_rtc(uint64_t p, irig_time_t *t) {
    static const uint16_t cum[12] = { 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334 };

    uint32_t year = (uint32_t)(p >> 48) & 0xFFFF;
    uint32_t mon = (uint32_t)(p >> 40) & 0xFF;
    uint32_t day = (uint32_t)(p >> 32) & 0xFF;
    uint32_t hour = (uint32_t)(p >> 24) & 0xFF;
    uint32_t min = (uint32_t)(p >> 16) & 0xFF;
    uint32_t sec = (uint32_t)(p >> 8) & 0xFF;

    if (mon < 1) mon = 1;
    if (mon > 12) mon = 12;
    if (day < 1) day = 1;
    if (day > 31) day = 31;
    if (hour > 23) hour = 23;
    if (min > 59) min = 59;
    if (sec > 59) sec = 59;

    uint32_t doy = cum[mon - 1] + day;
    if (is_leap(year) && mon > 2) doy++;
    if (doy > days_in_year(year)) doy = days_in_year(year);

    t->year = year;
    t->doy = doy;
    t->sod = hour * 3600 + min * 60 + sec;
}

void irig_time_add_second(irig_time_t *t) {
    t->sod++;
    if (t->sod >= 86400) {
        t->sod = 0;
        t->doy++;
        if (t->doy > days_in_year(t->year)) {
            t->doy = 1;
            t->year++;
        }
    }
}




static void put_bits(uint8_t *el, int start, int nbits, uint32_t v) {
    for (int b = 0; b < nbits; b++)
        el[start + b] = ((v >> b) & 1) ? IRIG_ONE : IRIG_ZERO;
}

static uint32_t get_bits(const uint8_t *el, int start, int nbits) {
    uint32_t v = 0;
    for (int b = 0; b < nbits; b++)
        if (el[start + b] == IRIG_ONE) v |= (1u << b);
    return v;
}

void irig_encode(const irig_time_t *t, uint8_t el[IRIG_ELEMENTS]) {
    for (int i = 0; i < IRIG_ELEMENTS; i++) el[i] = IRIG_ZERO;

    uint32_t sod = t->sod % 86400;
    uint32_t sec = sod % 60;
    uint32_t min = (sod / 60) % 60;
    uint32_t hour = sod / 3600;
    uint32_t doy = t->doy;
    if (doy < 1) doy = 1;
    if (doy > 366) doy = 366;
    uint32_t yr = t->year % 100;

    put_bits(el, 1, 4, sec % 10);
    put_bits(el, 6, 3, sec / 10);

    put_bits(el, 10, 4, min % 10);
    put_bits(el, 15, 3, min / 10);

    put_bits(el, 20, 4, hour % 10);
    put_bits(el, 25, 2, hour / 10);

    put_bits(el, 30, 4, doy % 10);
    put_bits(el, 35, 4, (doy / 10) % 10);
    put_bits(el, 40, 2, doy / 100);

    put_bits(el, 50, 4, yr % 10);
    put_bits(el, 55, 4, yr / 10);


    for (int k = 0; k < 17; k++) {
        int idx = (k < 9) ? (80 + k) : (90 + (k - 9));
        el[idx] = ((sod >> k) & 1) ? IRIG_ONE : IRIG_ZERO;
    }


    el[0] = IRIG_MARK;
    for (int p = 9; p <= 99; p += 10) el[p] = IRIG_MARK;
}

int irig_decode(const uint8_t el[IRIG_ELEMENTS], irig_time_t *t) {
    if (el[0] != IRIG_MARK) return -1;
    for (int p = 9; p <= 99; p += 10)
        if (el[p] != IRIG_MARK) return -1;

    for (int i = 0; i < IRIG_ELEMENTS; i++)
        if (el[i] == IRIG_MARK && i != 0 && (i % 10) != 9) return -1;

    uint32_t sec = get_bits(el, 1, 4) + 10 * get_bits(el, 6, 3);
    uint32_t min = get_bits(el, 10, 4) + 10 * get_bits(el, 15, 3);
    uint32_t hour = get_bits(el, 20, 4) + 10 * get_bits(el, 25, 2);
    uint32_t doy = get_bits(el, 30, 4) + 10 * get_bits(el, 35, 4) + 100 * get_bits(el, 40, 2);
    uint32_t yr = get_bits(el, 50, 4) + 10 * get_bits(el, 55, 4);

    if (sec > 59 || min > 59 || hour > 23 || doy < 1 || doy > 366) return -2;

    uint32_t sod = hour * 3600 + min * 60 + sec;
    uint32_t sbs = get_bits(el, 80, 9) | (get_bits(el, 90, 7) << 9) | (get_bits(el, 97, 1) << 16);
    if (sbs != sod) return -3;

    t->year = yr;
    t->doy = doy;
    t->sod = sod;
    return 0;
}

static int roundtrip(uint32_t year, uint32_t doy, uint32_t sod) {
    irig_time_t a = { year, doy, sod }, b;
    uint8_t el[IRIG_ELEMENTS];
    irig_encode(&a, el);
    if (irig_decode(el, &b) != 0) return 0;
    return b.year == year % 100 && b.doy == doy && b.sod == sod;
}

static uint64_t pack(uint32_t y, uint32_t mo, uint32_t d, uint32_t h, uint32_t mi, uint32_t s) {
    return ((uint64_t)y << 48) | ((uint64_t)mo << 40) | ((uint64_t)d << 32) |
           ((uint64_t)h << 24) | ((uint64_t)mi << 16) | ((uint64_t)s << 8);
}

int irig_selftest(void) {
    irig_time_t t;
    uint8_t el[IRIG_ELEMENTS];


    irig_time_from_rtc(pack(2026, 11, 17, 12, 34, 56), &t);
    if (t.doy != 321 || t.sod != 12 * 3600 + 34 * 60 + 56 || t.year != 2026) return 1;
    irig_time_from_rtc(pack(2024, 12, 31, 23, 59, 59), &t);
    if (t.doy != 366 || t.sod != 86399) return 2;
    irig_time_from_rtc(pack(2024, 3, 1, 0, 0, 0), &t);
    if (t.doy != 61) return 3;


    if (!roundtrip(2026, 321, 45296)) return 4;
    if (!roundtrip(2024, 366, 86399)) return 5;
    if (!roundtrip(2000, 1, 0)) return 6;
    if (!roundtrip(2099, 199, 3599)) return 7;


    t.year = 2026; t.doy = 321; t.sod = 12 * 3600 + 34 * 60 + 56;
    irig_encode(&t, el);
    if (el[0] != IRIG_MARK || el[99] != IRIG_MARK || el[49] != IRIG_MARK) return 8;

    if (el[1] != 0 || el[2] != 1 || el[3] != 1 || el[4] != 0) return 9;
    if (el[6] != 1 || el[7] != 0 || el[8] != 1) return 10;

    if (get_bits(el, 30, 4) != 1 || get_bits(el, 35, 4) != 2 || get_bits(el, 40, 2) != 3) return 11;


    t.year = 2026; t.doy = 365; t.sod = 86399;
    irig_time_add_second(&t);
    if (t.year != 2027 || t.doy != 1 || t.sod != 0) return 12;
    t.year = 2024; t.doy = 365; t.sod = 86399;
    irig_time_add_second(&t);
    if (t.year != 2024 || t.doy != 366 || t.sod != 0) return 13;


    const int16_t *z = irig_segment(IRIG_ZERO);
    const int16_t *o = irig_segment(IRIG_ONE);
    const int16_t *m = irig_segment(IRIG_MARK);
    if (z[0] != 0 || o[0] != 0 || m[0] != 0) return 14;
    if (m[2 * 12] != AMP_HIGH || z[2 * 12] != AMP_HIGH) return 15;
    if (z[2 * (48 * 3 + 12)] != AMP_LOW * 8000 / 8000) return 16;
    if (o[2 * (48 * 4 + 12)] != AMP_HIGH) return 17;
    if (o[2 * (48 * 5 + 12)] != AMP_LOW) return 18;
    return 0;
}

#ifndef IRIG_HOST_TEST

extern uint64_t kernel_get_rtc_packed(void);

static volatile int g_busy = 0;
static volatile int g_stop = 0;
static volatile uint32_t g_frames = 0;
static uint32_t g_job_seconds = 0;
static uint32_t g_job_ms = 0;

static uint32_t rtc_second(uint64_t p) { return (uint32_t)(p >> 8) & 0xFF; }

static void irig_task(void) {
    uint8_t el[IRIG_ELEMENTS];
    irig_time_t t;



    uint64_t p = kernel_get_rtc_packed();
    uint32_t first = rtc_second(p);
    uint64_t guard = pit_get_ticks() + 2500;
    while (!g_stop && pit_get_ticks() < guard) {
        p = kernel_get_rtc_packed();
        if (rtc_second(p) != first) break;
        task_yield();
    }
    irig_time_from_rtc(p, &t);

    for (uint32_t n = 0; n < g_job_seconds && !g_stop; n++) {
        irig_encode(&t, el);
        for (int e = 0; e < IRIG_ELEMENTS && !g_stop; e++)
            ac97_write(irig_segment(el[e]), IRIG_SEG_FRAMES);
        irig_time_add_second(&t);
        g_frames++;
    }

    if (g_stop)
        ac97_stop();
    else
        ac97_drain();
    g_busy = 0;
}

static void tone_task(void) {
    ac97_test_tone(g_job_ms);
    g_busy = 0;
}

static int launch(const char *name, void (*entry)(void)) {
    if (!ac97_ready()) return IRIG_ERR_NO_AUDIO;
    if (g_busy) return IRIG_ERR_BUSY;

    g_busy = 1;
    g_stop = 0;
    g_frames = 0;
    task_t *t = task_create(name, entry, 0);
    if (!t) {
        g_busy = 0;
        return IRIG_ERR_TASK;
    }
    sched_add(t);
    return IRIG_OK;
}

int irig_start(uint32_t seconds) {
    if (seconds == 0) seconds = 1;
    g_job_seconds = seconds;
    return launch("IRIG", irig_task);
}

int audio_tone_start(uint32_t ms) {
    if (ms < 10) ms = 10;
    g_job_ms = ms;
    return launch("AC97TONE", tone_task);
}

void irig_stop(void) { g_stop = 1; }
int audio_busy_now(void) { return g_busy; }
uint32_t irig_frames_sent(void) { return g_frames; }



int audio_job_start(const char *name, void (*entry)(void)) { return launch(name, entry); }
void audio_job_end(void) { g_busy = 0; }
int audio_stop_requested(void) { return g_stop; }

#endif
