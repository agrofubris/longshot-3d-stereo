#pragma once

#include <cstddef>
#include <cstdint>

namespace mkwvk::stereo_replay {

// Hyrule Field native task+mesh pairs audited for storage writes. Each bit is captured once per trigger.
constexpr unsigned draw_bit(uint64_t key) {
    return key == 0x8e2f7af4245747efull ? 1u : key == 0x51183fe750d5d0c8ull ? 2u : 0u;
}

struct DepthLink {
    uint64_t frame = 0, indirect = 0;
    uint32_t id = 0, level = 0, layer = 0;
};

constexpr bool can_link(DepthLink a, DepthLink b) {
    return a.indirect && a.indirect == b.indirect && a.frame == b.frame && a.id && a.id == b.id &&
           a.level == b.level && a.layer == b.layer;
}

// Bit-exact D32: a write in the producer that is still present at the consumer.
constexpr bool keeps_replayed_depth(uint32_t before, uint32_t after, uint32_t consumer) {
    return before != after && after == consumer;
}

struct Difference {
    size_t changed_left = 0, changed_right = 0, different = 0;
};

inline Difference compare(const uint8_t* seed_left, const uint8_t* left, const uint8_t* right, size_t texels,
                          size_t stride, size_t significant, const uint8_t* seed_right = nullptr) {
    if (!seed_right) seed_right = seed_left;
    Difference diff;
    for (size_t i = 0; i < texels; i++, seed_left += stride, seed_right += stride, left += stride, right += stride) {
        bool a = false, b = false, c = false;
        for (size_t byte = 0; byte < significant; byte++) {
            a |= seed_left[byte] != left[byte];
            b |= seed_right[byte] != right[byte];
            c |= left[byte] != right[byte];
        }
        diff.changed_left += a;
        diff.changed_right += b;
        diff.different += c;
    }
    return diff;
}

} // namespace mkwvk::stereo_replay
