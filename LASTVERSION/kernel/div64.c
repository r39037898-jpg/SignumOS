#include "types.h"

static uint64_t udivmod64(uint64_t n, uint64_t d, uint64_t *rem) {

    if ((uint32_t)(n >> 32) == 0 && (uint32_t)(d >> 32) == 0 && (uint32_t)d != 0) {
        uint32_t n32 = (uint32_t)n;
        uint32_t d32 = (uint32_t)d;
        if (rem) *rem = n32 % d32;
        return n32 / d32;
    }


    uint64_t q = 0, r = 0;
    for (int i = 63; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1);
        if (r >= d) {
            r -= d;
            q |= (uint64_t)1 << i;
        }
    }
    if (rem) *rem = r;
    return q;
}

uint64_t __udivdi3(uint64_t n, uint64_t d) {
    return udivmod64(n, d, 0);
}

uint64_t __umoddi3(uint64_t n, uint64_t d) {
    uint64_t r;
    udivmod64(n, d, &r);
    return r;
}


uint64_t __udivmoddi4(uint64_t n, uint64_t d, uint64_t *rem) {
    return udivmod64(n, d, rem);
}
