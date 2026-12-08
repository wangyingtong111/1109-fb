#include <stdint.h>

struct pair {
    uint32_t a;
    uint32_t b;
    uint16_t c;
};

uint32_t sink(struct pair p);

uint32_t compute(uint32_t x) {
    struct pair local;
    local.a = x + 1u;
    local.b = x * 7u;
    local.c = (uint16_t)(x & 0xffffu);

    /* First stop: the aggregate is split across a register and the stack. */
    uint32_t first = local.a + local.b;

    /* Second stop: after the optimizer drops the now-dead member, only the
       surviving pieces remain observable. */
    local.b = local.a ^ 0x5a5a5a5au;
    uint32_t second = local.b + local.c;

    return sink(local) + first + second;
}
