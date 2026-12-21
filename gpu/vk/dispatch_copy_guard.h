// (stereo) The 149.6 MiB range of the `c0 + 0x880` storage table that two eye-dependent compute dispatches never write.
//
// Included by vk_draw.cpp (build_descriptors uses it): Program and Stage from vk_shader.h, BufferRef and `host` from
// vk_internal.h.
//
// 4b03b3040d7cf076 and 26fe0c70ab9fc547 (one cached variant each) bind element 0 of the table as a writable `bare` storage
// buffer, so the right eye's save/restore copied all of it (eight transfers of 149.6 MiB a frame, 4.1 ms of GPU at Link's Open
// prompt). Their only stores that can reach it are the address-based fallbacks behind the sized bindings; the shader's store
// base (binding 8 for 4b03, binding 1 for 26fe) plus an unsigned 32-bit record offset lies above the table's end for every
// binding set that passes the proof below, so no store lands in the slice. The proof is made on every build of the descriptors
// from the resolved bindings: the exact shader variant, the descriptor layout, the sized bindings, the store base above the
// table, and the guest and Vulkan ranges disjoint from it. Anything else keeps the table in the saved ranges, as before.
#pragma once
#include <array>
#include <cstdint>
#include "vk_internal.h"
#include "vk_shader.h"
#include "vk_stereo_eyes.h"

namespace mkwvk {

struct DispatchGuardSpec {
    uint64_t key, variant;
    uint32_t table_binding, store_index;
    std::array<uint32_t, 5> sized_offsets;
    size_t sized_count;
};

constexpr DispatchGuardSpec dispatch_guard_specs[] = {
    {0x4b03b3040d7cf076ull, 0x010d940001be85d8ull, 9, 4, {0x40, 0x50, 0x60, 0x70, 0x80}, 5},
    {0x26fe0c70ab9fc547ull, 0x000e9900000d4157ull, 3, 0, {0x110, 0x120}, 2},
};

inline const DispatchGuardSpec* dispatch_guard_spec(uint64_t key) {
    for (const DispatchGuardSpec& s : dispatch_guard_specs)
        if (s.key == key) return &s;
    return nullptr;
}

struct DispatchGuardRange {
    BufferRef buffer;
    uint64_t address = 0, base = 0, bytes = 0, saved = 0;
    uint32_t binding = 0, element = 0, bank = 0, word = 0;
    bool bare = false;
};

inline bool dispatch_guard_valid_range(uint64_t begin, uint64_t bytes) {
    return bytes && begin <= UINT64_MAX - bytes;
}

inline bool dispatch_guard_disjoint(uint64_t a, uint64_t n, uint64_t b, uint64_t m) {
    return dispatch_guard_valid_range(a, n) && dispatch_guard_valid_range(b, m) && (a + n <= b || b + m <= a);
}

// (the guest address a range's base resolves to, 0 unless the whole range is contiguous guest memory)
inline uint64_t dispatch_guard_guest(const DispatchGuardRange& range) {
    constexpr uint64_t virtual_base = 1ull << 40;
    if (!dispatch_guard_valid_range(range.base, range.bytes)) return 0;
    if (range.base >= virtual_base) {
        uint64_t contiguous = 0;
        if (!host->gpu_ptr(range.base, &contiguous) || contiguous < range.bytes) return 0;
    }
    const uint64_t guest = host->gpu_guest(range.base);
    if (!guest || !dispatch_guard_valid_range(guest, range.bytes) ||
        host->gpu_guest(range.base + range.bytes - 1) != guest + range.bytes - 1) return 0;
    return guest;
}

// (one per stage of the dispatches that may qualify: collects the storage bindings build_descriptors resolves, then notes the
// ranges to save. Without a proof every range is noted exactly as before)
struct DispatchGuard {
    const DispatchGuardSpec* spec = nullptr;
    std::array<DispatchGuardRange, 8> ranges{};
    size_t count = 0;
    uint32_t mapping_generation = 0;

    DispatchGuard(const Program& p, const Stage& st, bool indirect, const DispatchGuardSpec* expected) {
        if (!expected || p.variant != expected->variant) return;
        const auto& descriptors = st.info.storage_buffers_descriptors;
        if (!p.compute || p.stages.size() != 1 || st.nvn_stage != 5 || indirect || !st.info.stores_global_memory ||
            !st.info.image_buffer_descriptors.empty() || descriptors.size() != expected->sized_count + 1) return;
        for (size_t i = 0; i < expected->sized_count; ++i) {
            const auto& d = descriptors[i];
            if (d.count != 1 || d.cbuf_index != 0 || d.cbuf_offset != expected->sized_offsets[i]) return;
        }
        const auto& table = descriptors.back();
        if (table.cbuf_index != 0 || table.cbuf_offset != 0x880 || table.count != 3 || !table.is_written) return;
        spec = expected;
        mapping_generation = host->vmap_generation();
    }

    void note(const DispatchGuardRange& range) {
        if (spec) ranges[count++] = range;   // (the verified descriptor counts fit the array)
        else if (range.saved) stereo_eyes_note_write(range.buffer.buffer, range.buffer.offset, range.saved);
    }

    // (whether the table's range can be left out of the saved ranges for the bindings noted)
    bool proven() const {
        if (!spec) return false;
        const auto& table = ranges[spec->sized_count];
        const auto& store = ranges[spec->store_index];
        if (count != spec->sized_count + 3 || table.binding != spec->table_binding || table.element != 0 ||
            table.bank != 0 || table.word != 0x880 || !table.bare || !table.buffer ||
            table.address != table.base || !table.saved || table.saved != table.bytes ||
            !dispatch_guard_valid_range(table.base, table.bytes) ||
            !dispatch_guard_valid_range(table.buffer.offset, table.bytes)) return false;
        if (ranges[spec->sized_count + 1].address || ranges[spec->sized_count + 2].address) return false;
        constexpr uint64_t max_store_extent = uint64_t(UINT32_MAX) + 8 + 4;
        if (!store.buffer || store.bank != 0 || store.word != spec->sized_offsets[spec->store_index] ||
            store.address != store.base || store.address < table.base + table.bytes ||
            !dispatch_guard_valid_range(store.address, max_store_extent)) return false;
        const uint64_t table_guest = dispatch_guard_guest(table);
        if (!table_guest) return false;
        for (size_t i = 0; i < spec->sized_count; ++i) {
            const auto& other = ranges[i];
            if (!other.buffer) return false;
            const uint64_t guest = dispatch_guard_guest(other);
            if (!guest || !dispatch_guard_disjoint(guest, other.bytes, table_guest, table.bytes)) return false;
            if (other.buffer.buffer == table.buffer.buffer &&
                !dispatch_guard_disjoint(other.buffer.offset, other.bytes, table.buffer.offset, table.bytes)) return false;
        }
        return mapping_generation == host->vmap_generation();
    }

    // (after the stage's storage bindings: the ranges to save, the table's left out when proven)
    void finish() const {
        if (!spec) return;
        const bool omit = proven();
        for (size_t i = 0; i < count; ++i) {
            const auto& range = ranges[i];
            if (range.saved && !(omit && i == spec->sized_count))
                stereo_eyes_note_write(range.buffer.buffer, range.buffer.offset, range.saved);
        }
    }
};

}  // namespace mkwvk
