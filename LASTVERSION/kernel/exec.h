
#pragma once
#include "types.h"
#include "fat16.h"
#include "task.h"

#define TKX_MAGIC 0x31584B54UL
#define TKX_VERSION 3

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint32_t version;
    uint32_t entry_offset;
    uint32_t image_size;
    uint32_t stack_size;
    uint32_t bss_size;
    uint32_t reloc_count;
} tkx_header_t;

typedef enum {
    EXEC_OK = 0,
    EXEC_ERR_NOT_FOUND = -1,
    EXEC_ERR_IS_DIR = -2,
    EXEC_ERR_TOO_SMALL = -3,
    EXEC_ERR_NOMEM = -4,
    EXEC_ERR_IO = -5,
    EXEC_ERR_BAD_MAGIC = -6,
    EXEC_ERR_BAD_ENTRY = -7,
    EXEC_ERR_TRUNCATED = -8,
    EXEC_ERR_TASK = -9,
    EXEC_ERR_BAD_VERSION = -10,
    EXEC_ERR_BAD_RELOC = -11,
} exec_result_t;

int exec_load(fat16_volume_t *vol, const char *filename, task_t **out_task);


const char *exec_strerror(int result);
