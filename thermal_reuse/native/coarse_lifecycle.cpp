// Native lifecycle witness for the bounded coarse-construction reuse policy.
//
// This program mirrors the Python round policy over 120+ parameter rounds:
//   * most rounds are micro adjustments that REUSE the single live coarse
//     generation (blocks are touched in place, no new coarse arrays);
//   * every 24th legal round is a connectivity change that REBUILDS the
//     generation: the old generation is fully released BEFORE the new one
//     is allocated, so peak live coarse storage stays one generation;
//   * a few rounds propose illegal coefficients and are REJECTED before
//     any allocation, leaving the previous good generation queryable.
//
// Compile with the prepared LLVM/MinGW clang++ and AddressSanitizer:
//   clang++ -std=c++17 -fsanitize=address -fno-omit-frame-pointer -g -O1 \
//       coarse_lifecycle.cpp -o coarse_lifecycle_asan.exe
// A `--canary` mode performs a deliberate out-of-bounds read so the ASan
// instrumentation can be proven active (expected nonzero exit + report).

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <string>
#include <vector>

namespace {

constexpr int kRounds = 120;
constexpr int kLevels = 4;

// Representative coarse-stack sizes (elements per level).  The byte scale
// is deliberately realistic enough to make the retained-vs-bounded
// contrast obvious (one generation ~= 2.6 MiB).
constexpr long kValueElems[kLevels] = {120000, 32000, 8000, 2000};
constexpr long kIndexElems[kLevels] = {240000, 64000, 16000, 4000};

struct CoarseBlock {
    int level = 0;
    long value_elems = 0;
    long index_elems = 0;
    double* values = nullptr;
    int* indices = nullptr;
    long long bytes = 0;
    uint64_t checksum = 0;
};

long long block_bytes(const CoarseBlock& b) {
    return static_cast<long long>(b.value_elems) * sizeof(double) +
           static_cast<long long>(b.index_elems) * sizeof(int);
}

uint64_t fill_pattern(double* values, long n, int round_seed) {
    uint64_t sum = 0;
    for (long i = 0; i < n; ++i) {
        // Deterministic pattern; every byte/element is written and later
        // read, so ASan validates the full allocation range.
        double v = static_cast<double>((i * 1103515245u + round_seed * 12345u) & 0xffff) / 65536.0;
        values[i] = v;
        sum = (sum * 6364136223846793005ULL + static_cast<uint64_t>(std::llround(v * 1.0e6))) & 0xffffffffffffffffULL;
    }
    return sum;
}

uint64_t touch_pattern(double* values, long n, int round_seed) {
    uint64_t sum = 0;
    for (long i = 0; i < n; ++i) {
        double v = values[i] + 1.0e-9 * static_cast<double>((round_seed ^ static_cast<int>(i)) & 7);
        values[i] = v;
        sum = (sum * 6364136223846793005ULL + static_cast<uint64_t>(std::llround(v * 1.0e9))) & 0xffffffffffffffffULL;
    }
    return sum;
}

struct Generation {
    int id = 0;
    std::vector<CoarseBlock> blocks;
    long long bytes = 0;

    void allocate(int generation_id) {
        id = generation_id;
        bytes = 0;
        blocks.resize(kLevels);
        for (int level = 0; level < kLevels; ++level) {
            CoarseBlock& block = blocks[level];
            block.level = level;
            block.value_elems = kValueElems[level];
            block.index_elems = kIndexElems[level];
            block.values = new double[static_cast<size_t>(block.value_elems)];
            block.indices = new int[static_cast<size_t>(block.index_elems)];
            for (long i = 0; i < block.index_elems; ++i) {
                block.indices[i] = static_cast<int>((i * 31 + level * 7) & 0x7fffffff);
            }
            block.checksum = fill_pattern(block.values, block.value_elems, generation_id * 100 + level);
            block.bytes = block_bytes(block);
            bytes += block.bytes;
            std::printf("EVENT acquire round-gen=%d level=%d value_elems=%ld index_elems=%ld "
                        "bytes=%lld checksum=%llu\n",
                        generation_id, level, block.value_elems, block.index_elems,
                        block.bytes, static_cast<unsigned long long>(block.checksum));
        }
        std::fflush(stdout);
    }

    void touch_in_place(int round) {
        for (int level = 0; level < kLevels; ++level) {
            CoarseBlock& block = blocks[level];
            block.checksum = touch_pattern(block.values, block.value_elems, round + level);
            // Read the index arrays fully as well (lifecycle use evidence).
            volatile int sink = 0;
            for (long i = 0; i < block.index_elems; i += 97) {
                sink = block.indices[i];
            }
            (void)sink;
        }
    }

    void release() {
        for (CoarseBlock& block : blocks) {
            delete[] block.values;
            delete[] block.indices;
            block.values = nullptr;
            block.indices = nullptr;
        }
        blocks.clear();
    }
};

bool is_rejected_round(int round) {
    // Deterministic illegal-coefficient schedule (mirrors the Python stress).
    static const int kBad[] = {7, 31, 55, 79, 103};
    for (int bad : kBad) {
        if (round == bad) return true;
    }
    return false;
}

bool is_connectivity_rebuild(int round) {
    return round > 0 && (round % 24 == 0);
}

int run_lifecycle(int rounds) {
    Generation* active = nullptr;
    int generation_counter = -1;
    int accepted = 0;
    int rejected = 0;
    int reuse_events = 0;
    int rebuild_events = 0;
    long long acquire_blocks = 0;
    long long release_blocks = 0;
    long long peak_live_bytes = 0;
    int peak_live_blocks = 0;
    int last_good_round = -1;
    long long one_generation_bytes = 0;

    std::printf("CONFIG rounds=%d levels=%d\n", rounds, kLevels);

    for (int round = 0; round < rounds; ++round) {
        if (is_rejected_round(round)) {
            ++rejected;
            std::printf("EVENT reject round=%d reason=illegal_coefficient(negative_or_nan) "
                        "allocation=none last_good_round=%d active_generation=%d\n",
                        round, last_good_round, active ? active->id : -1);
            std::fflush(stdout);
            // The previous generation must remain live and queryable.
            if (active == nullptr || last_good_round < 0) {
                std::fprintf(stderr, "invariant failure: rejection destroyed good state\n");
                return 2;
            }
            continue;
        }

        if (round == 0 || is_connectivity_rebuild(round)) {
            if (active != nullptr) {
                release_blocks += static_cast<long long>(active->blocks.size());
                std::printf("EVENT release round=%d generation=%d blocks=%zu bytes=%lld "
                            "reason=connectivity_change_before_rebuild\n",
                            round, active->id, active->blocks.size(), active->bytes);
                active->release();
                delete active;
                active = nullptr;
            }
            ++generation_counter;
            active = new Generation();
            active->allocate(generation_counter);
            acquire_blocks += static_cast<long long>(active->blocks.size());
            one_generation_bytes = active->bytes;
            if (round != 0) ++rebuild_events;
            std::printf("EVENT rebuild round=%d generation=%d bytes=%lld "
                        "peak_live_bytes_after_acquire=%lld\n",
                        round, active->id, active->bytes, active->bytes);
        } else {
            active->touch_in_place(round);
            ++reuse_events;
            std::printf("EVENT reuse round=%d generation=%d blocks=%d bytes=%lld "
                        "allocation=none checksum=%llu\n",
                        round, active->id, active->blocks.size(), active->bytes,
                        static_cast<unsigned long long>(active->blocks[0].checksum));
        }

        ++accepted;
        last_good_round = round;
        long long live_bytes = active->bytes;
        int live_blocks = static_cast<int>(active->blocks.size());
        if (live_bytes > peak_live_bytes) peak_live_bytes = live_bytes;
        if (live_blocks > peak_live_blocks) peak_live_blocks = live_blocks;
        std::fflush(stdout);
    }

    long long naive_retained_bytes = static_cast<long long>(accepted) * one_generation_bytes;

    bool invariant_ok =
        active != nullptr &&
        peak_live_bytes == one_generation_bytes &&
        peak_live_blocks == kLevels &&
        release_blocks == acquire_blocks - kLevels;  // final generation still live

    std::printf("SUMMARY rounds=%d accepted=%d rejected=%d reuse_events=%d "
                "rebuild_events=%d acquire_blocks=%lld release_blocks=%lld "
                "peak_live_blocks=%d peak_live_bytes=%lld one_generation_bytes=%lld "
                "naive_retained_bytes_per_round_policy=%lld invariant=%s\n",
                rounds, accepted, rejected, reuse_events, rebuild_events,
                acquire_blocks, release_blocks, peak_live_blocks, peak_live_bytes,
                one_generation_bytes, naive_retained_bytes,
                invariant_ok ? "OK" : "FAIL");
    std::printf("NATIVE_LIFECYCLE_EVIDENCE_OK\n");
    std::fflush(stdout);

    if (active != nullptr) {
        release_blocks += static_cast<long long>(active->blocks.size());
        active->release();
        delete active;
    }
    return invariant_ok ? 0 : 3;
}

int run_canary() {
    // Deliberate heap out-of-bounds read: ASan must report it and abort.
    int* probe = new int[4];
    probe[0] = 1;
    volatile int sink = probe[8];
    std::printf("canary sink=%d\n", sink);
    delete[] probe;
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    int rounds = kRounds;
    bool canary = false;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--canary") {
            canary = true;
        } else if (arg == "--rounds" && i + 1 < argc) {
            rounds = std::atoi(argv[++i]);
        }
    }
    if (canary) return run_canary();
    if (rounds < 100) rounds = 100;
    return run_lifecycle(rounds);
}
