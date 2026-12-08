#include <stdint.h>

struct frame_pair {
    uint32_t a;
    uint32_t b;
};

uint32_t sink(struct frame_pair p);

uint32_t frame_compute(uint32_t x) {
    struct frame_pair local;
    local.a = x + 3u;
    local.b = x - 5u;
    /* Force part of the aggregate onto the frame with an opaque use. */
    uint32_t sum = local.a + local.b;
    if (x == 0xdeadbeefu) {
        return sink(local);
    }
    return sum;
}
