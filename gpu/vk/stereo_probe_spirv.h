// (stereo) Which uniform buffer words a translated stage reads, from its SPIR-V: for the stereo probe (vk_stereo_probe.cpp),
// which lists the camera block's readers in every stage. Eden declares each constant buffer it reads as a Uniform variable
// named c<index> (shader_recompiler/backend/spirv/spirv_emit_context.cpp DefineConstBuffers: a struct of one array, its
// ArrayStride the element's size, one variable per element type) and reads it through OpAccessChain(var, 0, index). A
// constant index is a read of [index * stride, +stride); any other is a dynamic read of that buffer. Graphics stages' NVN
// uniform binding b is c(b + 3); c0-c2 are the driver's banks. Read from the SPIR-V, not the IR, so the translator's files
// (and the shader caches' stamp, nx2/translator_files.py) stay as they are. No Vulkan: tests/test_stereo_harness.py checks it.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace mkwvk::stereo_probe {

struct CbufReads {
    std::map<uint32_t, std::set<std::pair<uint32_t, uint32_t>>> fixed;   // (cbuf index: [byte offset, size) read at fixed places)
    std::set<uint32_t> dynamic;                                          // (cbuf indices read at a computed index)
    bool named = false;   // (the module named its constant buffers c<index>: without the names nothing can be told)
    // (storage buffers, named ssbo<n> by Eden: n counts Info::storage_buffers_descriptors leaving out the tables (count > 1).
    // A compute program's uniform blocks are among them: their addresses come from c0's table, vk_stereo_probe.cpp.
    // Accessed: every access chain, loaded or stored; written: those an OpStore or an atomic goes through)
    std::map<uint32_t, std::set<std::pair<uint32_t, uint32_t>>> ssbo_fixed, ssbo_written;
    std::set<uint32_t> ssbo_dynamic, ssbo_dynamic_written;
};

/// The reads into out; false when w is not a SPIR-V module
inline bool spirv_cbuf_reads(const uint32_t* w, size_t n, CbufReads& out) {
    if (n < 5 || w[0] != 0x07230203u) return false;
    enum : uint32_t {
        kOpName = 5, kOpDecorate = 71, kOpTypeInt = 21, kOpTypeArray = 28, kOpTypeStruct = 30, kOpTypePointer = 32,
        kOpConstant = 43, kOpVariable = 59, kOpAccessChain = 65, kOpInBoundsAccessChain = 66, kArrayStride = 6,
        kOpStore = 62, kOpAtomicFirst = 227, kOpAtomicLast = 242
    };
    std::unordered_map<uint32_t, uint32_t> cbuf_of;     // (variable id: cbuf index, from its name)
    std::unordered_map<uint32_t, uint32_t> ssbo_of;     // (variable id: storage buffer index, from its name)
    struct Chain {
        uint32_t ssbo, off, size;
        bool dynamic;
    };
    std::unordered_map<uint32_t, Chain> chains;   // (an access chain into a storage buffer: what a store through it writes)
    auto written = [&](uint32_t pointer) {
        const auto c = chains.find(pointer);
        if (c == chains.end()) return;
        if (c->second.dynamic) out.ssbo_dynamic_written.insert(c->second.ssbo);
        else out.ssbo_written[c->second.ssbo].insert({c->second.off, c->second.size});
    };
    std::unordered_map<uint32_t, uint32_t> stride_of;   // (array type id: its ArrayStride)
    std::unordered_map<uint32_t, uint32_t> member0_of;  // (struct type id: its first member's type)
    std::unordered_map<uint32_t, uint32_t> pointee_of;  // (pointer type id: the type it points to)
    std::unordered_map<uint32_t, uint32_t> type_of;     // (variable id: its pointer type)
    std::unordered_map<uint32_t, uint32_t> int_types;   // (integer type ids)
    std::unordered_map<uint32_t, uint32_t> constant;    // (integer constant id: its value)
    for (size_t i = 5; i < n;) {
        const uint32_t op = w[i] & 0xFFFFu, wc = w[i] >> 16;
        if (!wc || i + wc > n) break;
        const uint32_t* a = w + i + 1;   // (the operands)
        const uint32_t na = wc - 1;
        switch (op) {
        case kOpName:
            if (na >= 2) {
                const char* s = reinterpret_cast<const char*>(a + 1);
                const size_t room = (na - 1) * 4;
                size_t len = 0;
                while (len < room && s[len]) len++;
                const bool cbuf = len >= 2 && s[0] == 'c';
                const bool ssbo = len >= 5 && !strncmp(s, "ssbo", 4);
                if ((cbuf || ssbo) && len < room) {
                    uint32_t v = 0;
                    bool digits = true;
                    for (size_t k = cbuf ? 1 : 4; k < len; k++) {
                        if (s[k] < '0' || s[k] > '9' || v > 1000) digits = false;
                        else v = v * 10 + (uint32_t)(s[k] - '0');
                    }
                    if (digits) (cbuf ? cbuf_of : ssbo_of)[a[0]] = v;
                }
            }
            break;
        case kOpDecorate:
            if (na >= 3 && a[1] == kArrayStride) stride_of[a[0]] = a[2];
            break;
        case kOpTypeInt:
            if (na >= 2) int_types[a[0]] = a[1];
            break;
        case kOpTypeStruct:
            if (na >= 2) member0_of[a[0]] = a[1];
            break;
        case kOpTypePointer:
            if (na >= 3) pointee_of[a[0]] = a[2];
            break;
        case kOpConstant:
            if (na >= 3 && int_types.count(a[0])) constant[a[1]] = a[2];
            break;
        case kOpVariable:
            if (na >= 2) type_of[a[1]] = a[0];
            break;
        case kOpAccessChain:
        case kOpInBoundsAccessChain:
            if (na >= 3) {
                const auto sb = ssbo_of.find(a[2]);
                if (sb != ssbo_of.end()) {
                    uint32_t stride = 4;
                    const auto t = type_of.find(a[2]);
                    if (t != type_of.end()) {
                        const auto p = pointee_of.find(t->second);
                        const auto m = p == pointee_of.end() ? member0_of.end() : member0_of.find(p->second);
                        const auto s = m == member0_of.end() ? stride_of.end() : stride_of.find(m->second);
                        if (s != stride_of.end() && s->second) stride = s->second;
                    }
                    const auto k = na >= 5 ? constant.find(a[4]) : constant.end();
                    const bool dyn = k == constant.end();
                    Chain ch{sb->second, dyn ? 0u : k->second * stride, stride, dyn};
                    chains[a[1]] = ch;
                    if (dyn) out.ssbo_dynamic.insert(ch.ssbo);
                    else out.ssbo_fixed[ch.ssbo].insert({ch.off, ch.size});
                    break;
                }
                const auto c = cbuf_of.find(a[2]);
                if (c == cbuf_of.end()) break;
                // (the element's size: the variable's pointer type -> its struct -> its array -> the array's stride)
                uint32_t stride = 4;
                const auto t = type_of.find(a[2]);
                if (t != type_of.end()) {
                    const auto p = pointee_of.find(t->second);
                    const auto m = p == pointee_of.end() ? member0_of.end() : member0_of.find(p->second);
                    const auto s = m == member0_of.end() ? stride_of.end() : stride_of.find(m->second);
                    if (s != stride_of.end() && s->second) stride = s->second;
                }
                if (na < 5) {   // (the whole block or its array: every word)
                    out.dynamic.insert(c->second);
                    break;
                }
                const auto k = constant.find(a[4]);
                if (k == constant.end()) out.dynamic.insert(c->second);
                else out.fixed[c->second].insert({k->second * stride, stride});
            }
            break;
        case kOpStore:
            if (na >= 2) written(a[0]);
            break;
        default:
            if (op >= kOpAtomicFirst && op <= kOpAtomicLast && op != 227 /* OpAtomicLoad */ && na >= 3)
                written(op == 228 /* OpAtomicStore */ ? a[0] : a[2]);
            break;
        }
        i += wc;
    }
    out.named = !cbuf_of.empty() || !ssbo_of.empty();
    return true;
}

/// [offset, size) places merged into "0x30-0x70 0x120-0x128"
inline std::string ranges(const std::set<std::pair<uint32_t, uint32_t>>& places) {
    std::string out;
    char buf[48];
    uint32_t lo = 0, hi = 0;
    bool open = false;
    auto flush = [&] {
        if (open) snprintf(buf, sizeof buf, "%s%#x-%#x", out.empty() ? "" : " ", lo, hi), out += buf;
    };
    for (const auto& [off, size] : places) {
        if (open && off <= hi) {
            if (off + size > hi) hi = off + size;
            continue;
        }
        flush();
        lo = off, hi = off + size, open = true;
    }
    flush();
    return out;
}

/// The reads as text: "c3 0x30-0x70 0x120-0x128 dyn; c4 0x0-0x40" (fixed ranges merged, in order; "dyn": also read at a
/// computed index). Empty when nothing is read
inline std::string describe(const CbufReads& r) {
    std::set<uint32_t> all(r.dynamic);
    for (const auto& [c, _] : r.fixed) all.insert(c);
    std::string out;
    char buf[48];
    for (uint32_t c : all) {
        if (!out.empty()) out += "; ";
        snprintf(buf, sizeof buf, "c%u", c);
        out += buf;
        const auto f = r.fixed.find(c);
        if (f != r.fixed.end()) {
            uint32_t lo = 0, hi = 0;
            bool open = false;
            auto flush = [&] {
                if (open) snprintf(buf, sizeof buf, " %#x-%#x", lo, hi), out += buf;
            };
            for (const auto& [off, size] : f->second) {
                if (open && off <= hi) {
                    if (off + size > hi) hi = off + size;
                    continue;
                }
                flush();
                lo = off, hi = off + size, open = true;
            }
            flush();
        }
        if (r.dynamic.count(c)) out += " dyn";
    }
    return out;
}

}  // namespace mkwvk::stereo_probe
