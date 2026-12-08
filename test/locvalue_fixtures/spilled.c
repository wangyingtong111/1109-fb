#include <stdint.h>

struct spilled {
    uint32_t a;
    uint32_t b;
    uint64_t c;
};

uint64_t sink64(struct spilled p);

uint64_t spill_compute(uint32_t x) {
    struct spilled local;
    local.a = x + 11u;
    local.b = x * 3u;
    local.c = (uint64_t)x * 1000003u;
    /* Opaque call forces the aggregate onto the frame across the call. */
    uint64_t via_call = sink64(local);
    if (via_call == 0xffffffffffffffffu) {
        return local.a + local.b + local.c;
    }
    return via_call;
}
