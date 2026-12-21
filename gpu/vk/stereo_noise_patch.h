// (stereo) A pattern the game fixes to the screen, given the depth of the surface it is drawn on in the right eye.
//
// The light that comes up around an important item held out of a big chest (program 79ce11b9e1a29d45: the warm glow and
// the whitish clouds behind the item's beam) is drawn on a surface in the scene, but its clouds are a noise texture read at
// the pixel's own place on the screen: u = (x + w) / 2w of the clip position, plus the effect's own offsets. Both eyes read
// it at the same place of their own pictures, which the packing shows at infinity: the clouds lay at the greatest depth,
// far behind the chest they are drawn over (masterotaku, 2026-12-17; after-launch-requests.md, item 13).
//
// The right eye's camera is the left eye's moved sideways (stereo_math.h): a point at depth w lies k conv / w further left
// in its picture's u than in the left eye's. Read at u + k conv / w, the right eye's noise is the left eye's at the same
// point of the surface, which then carries it at its own depth. The fragment stage reads the noise at
// Fma(a, 1/w, offset) with a = (x + w) / 2: a patched stage adds du / w to the offset, du read from a push constant that the
// right eye's draw sets to k conv and the left eye's to 0 (vk_draw.cpp push_constants, stereo_plan_replay). The same
// a / w read as a plain product is the depth lookup at the pixel's own place: it is left as it is, as are the vertical
// places (a from y).
//
// Pure: the SPIR-V words in, patched in place; no Vulkan. tests/test_stereo_screen_noise.py runs it over a stage of its own.
#pragma once

#include <cstdint>
#include <cstring>
#include <map>
#include <set>
#include <unordered_map>
#include <vector>

/// The programs whose fragment stage reads a noise at the screen's place, to be patched (one so far)
#define STEREO_SCREEN_NOISE_PROG 0x79ce11b9e1a29d45ull
static inline bool stereo_screen_noise_prog(uint64_t key) { return key == STEREO_SCREEN_NOISE_PROG; }

/// The patch: in a fragment stage, each Fma(a, b, c) where a depends on an input's x and not its y, b on that input's w
/// and not its x or y, and a * b is also taken as a plain product (the screen place), gets c + du * b, du the float at
/// push constant offset `push_at`. How many were patched: 0 leaves the words as they were (not a fragment stage, no such
/// place, a push constant block of its own already, or words it cannot read)
static inline int stereo_screen_noise_patch(std::vector<uint32_t>& w, uint32_t push_at) {
    enum : uint32_t {
        kExtImport = 11, kExtInst = 12, kEntryPoint = 15, kTypeInt = 21, kTypeFloat = 22, kTypeStruct = 30,
        kTypePointer = 32, kConstant = 43, kFunction = 54, kVariable = 59, kLoad = 61, kAccessChain = 65,
        kInBoundsAccessChain = 66, kStore = 62, kDecorate = 71, kMemberDecorate = 72, kCompositeExtract = 81, kFAdd = 129, kFMul = 133,
        kStorageInput = 1, kStoragePush = 9, kModelFragment = 4, kDecoBlock = 2, kDecoOffset = 35, kFma = 50
    };
    if (w.size() < 5 || w[0] != 0x07230203u) return 0;
    struct Ins {
        size_t at;
        uint32_t n, op;
    };
    std::vector<Ins> ins;
    for (size_t i = 5; i < w.size();) {
        const uint32_t n = w[i] >> 16, op = w[i] & 0xffffu;
        if (!n || i + n > w.size()) return 0;
        ins.push_back({i, n, op});
        i += n;
    }
    uint32_t glsl = 0, f32 = 0, i32 = 0, zero = 0;
    bool fragment = false;
    size_t entry = SIZE_MAX, first_function = SIZE_MAX, last_annotation = SIZE_MAX;
    std::set<uint32_t> inputs;
    std::unordered_map<uint32_t, uint32_t> int_value;   // (32-bit integer constants: id -> value)
    for (size_t k = 0; k < ins.size(); k++) {
        const Ins& x = ins[k];
        const uint32_t* o = &w[x.at];
        if (x.op == kFunction && first_function == SIZE_MAX) first_function = k;
        if (first_function != SIZE_MAX) continue;
        if (x.op == kExtImport && x.n >= 3 && !std::memcmp(&o[2], "GLSL.std.450", 12)) glsl = o[1];
        if (x.op == kEntryPoint && x.n >= 3 && o[1] == kModelFragment) fragment = true, entry = k;
        if (x.op == kTypeFloat && x.n == 3 && o[2] == 32 && !f32) f32 = o[1];
        if (x.op == kTypeInt && x.n == 4 && o[2] == 32 && !i32) i32 = o[1];
        if (x.op == kDecorate || x.op == kMemberDecorate) last_annotation = k;
        if (x.op == kVariable && x.n >= 4 && o[3] == kStoragePush) return 0;   // (one push constant block an entry point)
        if (x.op == kVariable && x.n >= 4 && o[3] == kStorageInput) inputs.insert(o[2]);
        if (x.op == kConstant && x.n == 4) int_value[o[2]] = o[3];
    }
    if (!fragment || !glsl || !f32 || !i32 || first_function == SIZE_MAX || last_annotation == SIZE_MAX) return 0;
    for (size_t k = 0; k < ins.size() && !zero; k++)
        if (ins[k].op == kConstant && ins[k].n == 4 && w[ins[k].at + 1] == i32 && w[ins[k].at + 3] == 0) zero = w[ins[k].at + 2];

    // (what each value is made from: the inputs' components it depends on, bit 4 * input + component, 16 inputs at most)
    std::map<uint32_t, int> input_no;
    for (uint32_t v : inputs)
        if (input_no.size() < 16) input_no.emplace(v, (int)input_no.size());
    std::unordered_map<uint32_t, uint64_t> from;   // (value or pointer id: the components)
    std::unordered_map<uint32_t, uint32_t> whole;  // (a load of a whole input: its id -> the input)
    auto taint = [&](uint32_t id) -> uint64_t {
        const auto it = from.find(id);
        return it == from.end() ? 0 : it->second;
    };
    struct Fma {
        size_t k;
        uint32_t a, b, c;
    };
    std::vector<Fma> fmas;
    std::set<std::pair<uint32_t, uint32_t>> products;
    for (size_t k = first_function; k < ins.size(); k++) {
        const Ins& x = ins[k];
        const uint32_t* o = &w[x.at];
        if (x.op == kAccessChain || x.op == kInBoundsAccessChain) {
            if (x.n >= 5 && input_no.count(o[3])) {
                const auto c = int_value.find(o[4]);
                const uint32_t comp = c != int_value.end() ? c->second : 4;
                from[o[2]] = comp < 4 ? 1ull << (4 * input_no[o[3]] + comp) : 0xfull << (4 * input_no[o[3]]);
            } else if (x.n >= 4) {
                from[o[2]] = taint(o[3]);
            }
            continue;
        }
        if (x.op == kLoad && x.n >= 4) {
            if (input_no.count(o[3])) from[o[2]] = 0xfull << (4 * input_no[o[3]]), whole[o[2]] = o[3];
            else from[o[2]] = taint(o[3]);
            continue;
        }
        if (x.op == kStore && x.n >= 3) {   // (a private variable written: what it holds is what was stored)
            from[o[1]] |= taint(o[2]);
            continue;
        }
        if (x.op == kCompositeExtract && x.n >= 5) {
            const auto it = whole.find(o[3]);
            from[o[2]] = it != whole.end() && o[4] < 4 ? 1ull << (4 * input_no[it->second] + o[4]) : taint(o[3]);
            continue;
        }
        if (x.op == kExtInst && x.n >= 5) {
            uint64_t t = 0;
            for (uint32_t j = 5; j < x.n; j++) t |= taint(o[j]);
            from[o[2]] = t;
            if (o[3] == glsl && o[4] == kFma && x.n == 8 && o[1] == f32) fmas.push_back({k, o[5], o[6], o[7]});
            continue;
        }
        if (x.op == kFMul && x.n == 5) products.insert({o[3], o[4]}), products.insert({o[4], o[3]});
        if (x.n >= 3) {   // (anything else with a result: what its operands are made from)
            uint64_t t = 0;
            for (uint32_t j = 3; j < x.n; j++) t |= taint(o[j]);
            if (t) from[o[2]] |= t;
        }
    }
    std::vector<Fma> want;
    for (const Fma& f : fmas) {
        if (!products.count({f.a, f.b})) continue;
        const uint64_t ta = taint(f.a), tb = taint(f.b);
        for (int v = 0; v < (int)input_no.size(); v++) {
            const uint64_t x = 1ull << (4 * v), y = x << 1, wc = x << 3;
            if ((ta & x) && !(ta & y) && (tb & wc) && !(tb & (x | y))) {
                want.push_back(f);
                break;
            }
        }
    }
    if (want.empty()) return 0;

    uint32_t bound = w[3];
    const uint32_t st = bound++, p_st = bound++, p_f = bound++, var = bound++;
    const bool new_zero = !zero;
    if (new_zero) zero = bound++;
    std::vector<uint32_t> out;
    out.reserve(w.size() + 32 + 16 * want.size());
    auto put = [&](std::initializer_list<uint32_t> v) {
        out.push_back((uint32_t)v.size() << 16 | *v.begin());
        out.insert(out.end(), v.begin() + 1, v.end());
    };
    out.insert(out.end(), w.begin(), w.begin() + 5);
    size_t next = 0;
    for (size_t k = 0; k < ins.size(); k++) {
        const Ins& x = ins[k];
        if (k == first_function) {   // (the block's types and its variable, last of the module's globals)
            put({kTypeStruct, st, f32});
            put({kTypePointer, p_st, kStoragePush, st});
            put({kTypePointer, p_f, kStoragePush, f32});
            if (new_zero) put({kConstant, i32, zero, 0});
            put({kVariable, p_st, var, kStoragePush});
        }
        if (next < want.size() && want[next].k == k) {   // (c + du * b, before the Fma that takes it in c's place)
            const Fma& f = want[next++];
            const uint32_t ptr = bound++, du = bound++, m = bound++, c2 = bound++;
            put({kAccessChain, p_f, ptr, var, zero});
            put({kLoad, f32, du, ptr});
            put({kFMul, f32, m, du, f.b});
            put({kFAdd, f32, c2, f.c, m});
            const size_t at = out.size();
            out.insert(out.end(), w.begin() + (long)x.at, w.begin() + (long)(x.at + x.n));
            out[at + 7] = c2;
            continue;
        }
        const size_t at = out.size();
        out.insert(out.end(), w.begin() + (long)x.at, w.begin() + (long)(x.at + x.n));
        if (k == entry && w[1] >= 0x00010400u) {   // (SPIR-V 1.4 on: every global the entry point uses is in its interface)
            out.push_back(var);
            out[at] += 1u << 16;
        }
        if (k == last_annotation) {
            put({kDecorate, st, kDecoBlock});
            put({kMemberDecorate, st, 0, kDecoOffset, push_at});
        }
    }
    out[3] = bound;
    w.swap(out);
    return (int)want.size();
}
