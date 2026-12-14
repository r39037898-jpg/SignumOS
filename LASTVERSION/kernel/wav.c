#include "wav.h"
#include "ac97.h"
#include "alloc.h"
#include "irig.h"
#include "types.h"



#define WAV_BLK_FRAMES 512

#define WAV_BUF_BYTES 32768u
#define WAV_RD_BYTES 4096u



static volatile int g_playing = 0;

static uint8_t *g_buf = 0;
static uint32_t g_buf_pages = 0;
static fat16_stream_t g_st;



static uint32_t g_win_off = 0;
static uint32_t g_win_len = 0;
static uint32_t g_data_len = 0;
static uint32_t g_data_read = 0;

static uint32_t g_frames = 0;
static uint32_t g_stride = 0;
static uint32_t g_bytes = 0;
static uint32_t g_ch = 0;
static uint32_t g_rate = 0;

static int16_t g_blk[WAV_BLK_FRAMES * 2];



#ifdef WAV_HOST_TEST
static inline uint32_t irq_save(void) { return 0; }
static inline void irq_restore(uint32_t f) { (void)f; }
#else
static inline uint32_t irq_save(void) {
    uint32_t flags;
    __asm__ volatile ("pushfl\n\tpopl %0\n\tcli" : "=r"(flags) :: "memory");
    return flags;
}

static inline void irq_restore(uint32_t flags) {
    __asm__ volatile ("pushl %0\n\tpopfl" :: "r"(flags) : "memory", "cc");
}
#endif

static void release_buf(void) {
    if (!g_buf) return;
    uint32_t f = irq_save();
    free_pages(g_buf, g_buf_pages);
    irq_restore(f);
    g_buf = 0;
    g_buf_pages = 0;
}


static int read_guarded(void *dst, uint32_t cap) {
    uint32_t f = irq_save();
    int n = fat16_stream_read(&g_st, dst, cap);
    irq_restore(f);
    return n;
}




static uint16_t le16(const uint8_t *p) {
    return (uint16_t)(p[0] | (p[1] << 8));
}

static uint32_t le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int tag_eq(const uint8_t *p, const char *t) {
    return p[0] == (uint8_t)t[0] && p[1] == (uint8_t)t[1] &&
           p[2] == (uint8_t)t[2] && p[3] == (uint8_t)t[3];
}



static int wav_parse(const uint8_t *f, uint32_t size, uint32_t file_size,
                     wav_info_t *info, uint32_t *data_off_out) {
    if (size < 12 || !tag_eq(f, "RIFF") || !tag_eq(f + 8, "WAVE"))
        return WAV_ERR_FORMAT;

    uint16_t tag = 0, ch = 0, bits = 0;
    uint32_t rate = 0, data_off = 0, data_len = 0;
    int have_fmt = 0, have_data = 0;

    uint32_t pos = 12;
    while (pos + 8 <= size) {
        uint32_t body = pos + 8;
        uint32_t in_win = size - body;
        uint32_t in_file = file_size - body;
        uint32_t clen = le32(f + pos + 4);
        if (clen > in_file) clen = in_file;
        uint32_t vis = clen < in_win ? clen : in_win;

        if (tag_eq(f + pos, "fmt ")) {
            if (vis < 16) return WAV_ERR_FORMAT;
            tag = le16(f + body);
            ch = le16(f + body + 2);
            rate = le32(f + body + 4);
            bits = le16(f + body + 14);

            if (tag == 0xFFFE && clen >= 40 && vis >= 26) tag = le16(f + body + 24);
            have_fmt = 1;
        } else if (tag_eq(f + pos, "data") && !have_data) {
            data_off = body;
            data_len = clen;
            have_data = 1;
        }
        if (have_fmt && have_data) break;

        uint32_t adv = clen + (clen & 1u);
        if (adv > in_win) break;
        pos = body + adv;
    }

    if (!have_fmt || !have_data) return WAV_ERR_FORMAT;
    if (tag != 1) return WAV_ERR_UNSUPPORTED;
    if (ch < 1 || ch > 8) return WAV_ERR_UNSUPPORTED;
    if (bits != 8 && bits != 16 && bits != 24 && bits != 32) return WAV_ERR_UNSUPPORTED;
    if (rate < 1000 || rate > 192000) return WAV_ERR_UNSUPPORTED;

    uint32_t bytes = bits / 8u;
    uint32_t stride = (uint32_t)ch * bytes;
    uint32_t frames = data_len / stride;
    if (frames == 0) return WAV_ERR_FORMAT;

    g_frames = frames;
    g_stride = stride;
    g_bytes = bytes;
    g_ch = ch;
    g_rate = rate;
    g_data_len = frames * stride;

    info->rate = rate;
    info->channels = ch;
    info->bits = bits;
    info->frames = frames;
    *data_off_out = data_off;
    return WAV_OK;
}

static void win_drop(uint32_t keep_off) {
    uint32_t end = g_win_off + g_win_len;
    if (keep_off <= g_win_off) return;
    if (keep_off >= end) {
        g_win_off = end;
        g_win_len = 0;
        return;
    }
    uint32_t d = keep_off - g_win_off;
    uint32_t rest = g_win_len - d;
    for (uint32_t i = 0; i < rest; i++)
        g_buf[i] = g_buf[i + d];
    g_win_off = keep_off;
    g_win_len = rest;
}


static int win_fill(uint32_t keep_off) {
    win_drop(keep_off);

    while (g_data_read < g_data_len && g_win_len + 512u <= WAV_BUF_BYTES) {
        uint32_t cap = (WAV_BUF_BYTES - g_win_len) & ~511u;
        if (cap > WAV_RD_BYTES) cap = WAV_RD_BYTES;
        int n = read_guarded(g_buf + g_win_len, cap);
        if (n <= 0) return -1;
        uint32_t left = g_data_len - g_data_read;
        if ((uint32_t)n > left) n = (int)left;
        g_win_len += (uint32_t)n;
        g_data_read += (uint32_t)n;
    }

    win_drop(keep_off);
    return 0;
}


static inline int win_ensure(uint32_t keep_frame, uint32_t last_frame) {
    uint32_t need_end = (last_frame + 1u) * g_stride;
    if (need_end <= g_win_off + g_win_len) return 0;
    if (win_fill(keep_frame * g_stride) != 0) return -1;
    return (need_end <= g_win_off + g_win_len) ? 0 : -1;
}

static inline int32_t rd_sample(const uint8_t *p, uint32_t bytes) {
    switch (bytes) {
    case 1: return ((int32_t)p[0] - 128) * 256;
    case 2: return (int16_t)(p[0] | (p[1] << 8));
    case 3: return (int16_t)(p[1] | (p[2] << 8));
    default: return (int16_t)(p[2] | (p[3] << 8));
    }
}


static inline void get_frame(uint32_t idx, int32_t *l, int32_t *r) {
    const uint8_t *p = g_buf + (idx * g_stride - g_win_off);
    *l = rd_sample(p, g_bytes);
    *r = (g_ch >= 2) ? rd_sample(p + g_bytes, g_bytes) : *l;
}


static inline int32_t lerp(int32_t a, int32_t b, uint32_t frac) {
    return a + (((b - a) * (int32_t)(frac >> 1)) >> 15);
}




static void wav_task(void) {
    uint32_t idx = 0;
    uint32_t acc = 0;
    int err = 0;

    while (idx < g_frames && !err && !audio_stop_requested()) {
        uint32_t n = 0;
        while (n < WAV_BLK_FRAMES && idx < g_frames) {
            uint32_t last = (idx + 1 < g_frames) ? idx + 1 : idx;
            if (win_ensure(idx, last) != 0) { err = 1; break; }

            int32_t l, r;
            get_frame(idx, &l, &r);
            if (acc && idx + 1 < g_frames) {
                int32_t l2, r2;
                get_frame(idx + 1, &l2, &r2);
                uint32_t frac = (acc << 16) / AC97_RATE;
                l = lerp(l, l2, frac);
                r = lerp(r, r2, frac);
            }
            g_blk[n * 2] = (int16_t)l;
            g_blk[n * 2 + 1] = (int16_t)r;
            n++;


            acc += g_rate;
            while (acc >= AC97_RATE) {
                acc -= AC97_RATE;
                idx++;
            }
        }
        if (n) ac97_write(g_blk, n);
    }

    if (audio_stop_requested())
        ac97_stop();
    else
        ac97_drain();

    release_buf();
    g_playing = 0;
    audio_job_end();
}

int wav_start(fat16_volume_t *vol, const fat16_dirent_t *entry, wav_info_t *info) {
    if (!ac97_ready()) return WAV_ERR_NO_AUDIO;
    if (g_playing || audio_busy_now()) return WAV_ERR_BUSY;

    uint32_t size = entry->size;
    if (size < 44) return WAV_ERR_FORMAT;
    if (size > WAV_MAX_BYTES) return WAV_ERR_TOOBIG;

    g_buf_pages = WAV_BUF_BYTES / PAGE_SIZE;
    g_buf = (uint8_t *)alloc_pages(g_buf_pages);
    if (!g_buf) {
        g_buf_pages = 0;
        return WAV_ERR_NOMEM;
    }

    if (fat16_stream_open(vol, entry, &g_st) != 0) {
        release_buf();
        return WAV_ERR_READ;
    }


    uint32_t got = 0;
    while (got < WAV_BUF_BYTES && g_st.remaining > 0) {
        uint32_t cap = WAV_BUF_BYTES - got;
        if (cap > WAV_RD_BYTES) cap = WAV_RD_BYTES;
        int n = read_guarded(g_buf + got, cap);
        if (n < 0) {
            release_buf();
            return WAV_ERR_READ;
        }
        if (n == 0) break;
        got += (uint32_t)n;
    }
    if (got == 0) {
        release_buf();
        return WAV_ERR_READ;
    }

    wav_info_t inf;
    uint32_t data_off = 0;
    int rc = wav_parse(g_buf, got, size, &inf, &data_off);
    if (rc != WAV_OK) {
        release_buf();
        return rc;
    }
    if (info) *info = inf;



    uint32_t have = got - data_off;
    if (have > g_data_len) have = g_data_len;
    for (uint32_t i = 0; i < have; i++)
        g_buf[i] = g_buf[data_off + i];
    g_win_off = 0;
    g_win_len = have;
    g_data_read = have;


    g_playing = 1;
    rc = audio_job_start("WAVPLAY", wav_task);
    if (rc != IRIG_OK) {
        g_playing = 0;
        release_buf();
        if (rc == IRIG_ERR_NO_AUDIO) return WAV_ERR_NO_AUDIO;
        if (rc == IRIG_ERR_BUSY) return WAV_ERR_BUSY;
        return WAV_ERR_TASK;
    }
    return WAV_OK;
}

void wav_stop(void) {
    if (g_playing) irig_stop();
}

int wav_playing(void) {
    return g_playing;
}

const char *wav_strerror(int err) {
    switch (err) {
        case WAV_OK: return "Basarili";
        case WAV_ERR_NO_AUDIO: return "AC97 hazir degil ('ac97' ile durumu gor)";
        case WAV_ERR_BUSY: return "Baska bir ses isi suruyor";
        case WAV_ERR_READ: return "Dosya okunamadi [disk I/O]";
        case WAV_ERR_NOMEM: return "Calma tamponu icin bellek alinamadi";
        case WAV_ERR_FORMAT: return "Gecerli bir WAV dosyasi degil";
        case WAV_ERR_UNSUPPORTED: return "Desteklenmeyen WAV bicimi (PCM 8/16/24/32 bit, 1000-192000 Hz olmali)";
        case WAV_ERR_TOOBIG: return "Dosya cok buyuk (en fazla 100 MB)";
        case WAV_ERR_TASK: return "Calma gorevi olusturulamadi";
        default: return "Bilinmeyen hata";
    }
}
