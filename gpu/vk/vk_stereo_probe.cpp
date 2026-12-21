// (stereo) The stereo probe (milestone 2 of the stereo plan, in the spirit of the Star Fox port's RECOMP_STEREO_PROBE): which
// programs read which uniform buffer words, in every stage, and what the blocks they bind hold, so the game's camera block and its
// readers are known before the renderer draws a second eye. Off unless RX_VK_STEREO_PROBE_DIR=<folder> is set; then:
//   - programs.txt: one line per program key and stage, as each is translated or read from the program cache (so the whole run's
//     programs, captured or not): its key, stage index, NVN stage, the uniform words its SPIR-V reads (stereo_probe_spirv.h: "c3
//     0x30-0x70 dyn" is NVN binding 0, bytes 0x30 to 0x70 at fixed places and others at a computed index), Eden's used sizes
//     per buffer, and whether it writes memory (storage buffers, images, global stores, atomics).
//   - a capture: RX_VK_STEREO_PROBE frames (default 3) from the frame after <folder>/go appears (the file is then removed; make
//     it again for the next capture), or from frame RX_VK_STEREO_PROBE_AT. Capture n is cap<n>/: work.txt, one line per draw or
//     dispatch (frame, its order in the frame, the kind, the program, the target's size, each stage's bound uniform blocks:
//     NVN binding, address, size, inline or not, the block's content id), and blocks/<id>.bin, each distinct block's bytes
//     once (64 KB at most), listed in blocks.txt with the 16-byte-aligned places that hold a perspective w row (0 0 -1 0:
//     where a projection's last row may be).
// Every stage, compute too, reads binding b as c(b + 3). A compute program may also reach a block through an address in c0's
// table (vk_bank.cpp), which Eden turns into a storage buffer (ssbo<n>): so for a dispatch every bound compute block is listed
// and dumped (bound is not read: compare programs.txt), and each storage buffer whose address c0 holds is matched to the
// block it points into (x<n>=b<binding>+<offset>). A program whose pipeline is made from a module identifier never shows its
// SPIR-V to the probe, so it has no line in programs.txt: RX_VK_NO_PROGRAM_CACHE=1 translates every program, and notes it.
// Lines in the log: "vk: stereo probe: ...". A diagnostic: each capture costs a block read per binding of every draw.
#include "vk_stereo_probe.h"

#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_set>
#include <vector>
#ifdef _WIN32
#include <direct.h>
#else
#include <sys/stat.h>
#endif

#include "shader_recompiler/shader_info.h"
#include "stereo_probe_spirv.h"
#include "vk_internal.h"
#include "vk_shader.h"
#include "vk_state.h"
#include "vk_texture.h"

namespace mkwvk {
namespace {

const char* probe_dir() {
    static const char* d = [] {
        const char* e = getenv("RX_VK_STEREO_PROBE_DIR");
        return e && *e ? e : nullptr;
    }();
    return d;
}

void make_dir(const std::string& path) {
#ifdef _WIN32
    _mkdir(path.c_str());
#else
    mkdir(path.c_str(), 0755);
#endif
}

uint64_t fnv64(const uint8_t* p, size_t n) {
    uint64_t h = 1469598103934665603ull;
    for (size_t i = 0; i < n; i++) h = (h ^ p[i]) * 1099511628211ull;
    return h;
}

bool writes_memory(const Shader::Info& i) {
    if (i.stores_global_memory || i.uses_global_increment || i.uses_global_decrement) return true;
    for (const auto& d : i.storage_buffers_descriptors)
        if (d.is_written) return true;
    for (const auto& d : i.image_buffer_descriptors)
        if (d.is_written) return true;
    for (const auto& d : i.image_descriptors)
        if (d.is_written) return true;
    return false;
}

struct Probe {
    std::mutex mu;
    FILE* programs = nullptr;
    std::unordered_set<uint64_t> noted;   // (program key * 8 + stage)
    // (the capture)
    int frames = 3;
    int64_t at = -1;   // (RX_VK_STEREO_PROBE_AT: the first frame of an automatic capture; -1: none)
    int count = 0;     // (captures started)
    uint64_t first = 0, end = 0;   // (the frames being captured: [first, end); end 0: none)
    uint64_t last_checked = 0;
    uint64_t frame = 0;
    uint32_t seq = 0;   // (the work's order in the frame)
    FILE* work = nullptr;
    FILE* blocks = nullptr;
    std::string cap_dir;
    std::unordered_set<uint64_t> dumped;
    uint64_t draws = 0, dispatches = 0, dumped_bytes = 0;
};

Probe& probe() {
    static Probe p;
    static std::once_flag once;
    std::call_once(once, [] {
        const char* f = getenv("RX_VK_STEREO_PROBE");
        if (f && *f && atoi(f) > 0) p.frames = atoi(f);
        const char* a = getenv("RX_VK_STEREO_PROBE_AT");
        if (a && *a) p.at = atoll(a);
        make_dir(probe_dir());
        p.programs = fopen((std::string(probe_dir()) + "/programs.txt").c_str(), "w");
        if (p.programs)
            fprintf(p.programs, "# key stage nvn_stage | SPIR-V uniform reads (c<n>: binding n-3 in graphics stages) | Eden used sizes "
                                "| writes | storage buffers: <n>@c<bank>+<offset of its address> <accessed> [dyn] [w <written>]\n");
        logf("vk: stereo probe: on, into %s (%d frames a capture, started by %s/go%s)", probe_dir(), p.frames, probe_dir(),
             p.at >= 0 ? " or at frame RX_VK_STEREO_PROBE_AT" : "");
    });
    return p;
}

void close_capture(Probe& p) {
    if (p.work) fclose(p.work), p.work = nullptr;
    if (p.blocks) fclose(p.blocks), p.blocks = nullptr;
    logf("vk: stereo probe: capture %d done: frames %llu-%llu, %llu draws, %llu dispatches, %zu blocks (%llu KB), in %s", p.count,
         (unsigned long long)p.first, (unsigned long long)(p.end - 1), (unsigned long long)p.draws,
         (unsigned long long)p.dispatches, p.dumped.size(), (unsigned long long)(p.dumped_bytes >> 10), p.cap_dir.c_str());
    p.end = 0;
}

/// Whether frame f is in a capture, starting or ending one at a frame's change (under p.mu)
bool capturing(Probe& p, uint64_t f) {
    if (p.end && f >= p.end) close_capture(p);
    if (!p.end && f != p.last_checked) {
        p.last_checked = f;
        const std::string go = std::string(probe_dir()) + "/go";
        bool start = false;
        if (FILE* g = fopen(go.c_str(), "rb")) {
            fclose(g);
            remove(go.c_str());
            start = true;
        }
        if (p.at >= 0 && f + 1 >= (uint64_t)p.at) start = true, p.at = -1;
        if (start) {
            p.count++;
            p.first = f + 1, p.end = f + 1 + (uint64_t)p.frames;   // (whole frames: from the next)
            p.draws = p.dispatches = p.dumped_bytes = 0;
            p.dumped.clear();
            char name[32];
            snprintf(name, sizeof name, "/cap%d", p.count);
            p.cap_dir = std::string(probe_dir()) + name;
            make_dir(p.cap_dir);
            make_dir(p.cap_dir + "/blocks");
            p.work = fopen((p.cap_dir + "/work.txt").c_str(), "w");
            p.blocks = fopen((p.cap_dir + "/blocks.txt").c_str(), "w");
            if (p.work)
                fprintf(p.work, "# frame seq kind program WxH | per stage: s<nvn stage> [w] b<binding>=<addr>+<size>[i]:<block id> "
                                "(w: the stage writes memory; i: inline bytes) | dispatches: x<ssbo n>=b<uniform binding>+<offset>\n");
            if (p.blocks) fprintf(p.blocks, "# id size first_frame first_addr | perspective w rows at\n");
            logf("vk: stereo probe: capture %d: frames %llu-%llu into %s", p.count, (unsigned long long)p.first,
                 (unsigned long long)(p.end - 1), p.cap_dir.c_str());
        }
    }
    if (f != p.frame) p.frame = f, p.seq = 0;
    return p.end && f >= p.first && f < p.end && p.work;
}

/// The block's bytes (from memory), dumped once by content; its id (0: not read)
uint64_t block_id(Probe& p, const NvnState& s, int stage, int b) {
    const nvn_p_bind_buf& u = s.ubo[stage][b];
    std::vector<uint8_t> bytes;
    const uint64_t n = u.size < (64u << 10) ? u.size : (64u << 10);
    if (!u.addr || !n) return 0;
    bytes.resize((size_t)n);
    if (!memory_read_as_submitted(u.addr, bytes.data(), n)) return 0;
    const uint64_t id = fnv64(bytes.data(), bytes.size()) ^ bytes.size();
    if (!p.dumped.insert(id).second) return id;
    char name[64];
    snprintf(name, sizeof name, "/blocks/%016llx.bin", (unsigned long long)id);
    if (FILE* f = fopen((p.cap_dir + name).c_str(), "wb")) {
        fwrite(bytes.data(), 1, bytes.size(), f);
        fclose(f);
    }
    p.dumped_bytes += bytes.size();
    if (p.blocks) {
        fprintf(p.blocks, "%016llx %zu %llu %#llx |", (unsigned long long)id, bytes.size(), (unsigned long long)p.frame,
                (unsigned long long)u.addr);
        for (size_t o = 0; o + 16 <= bytes.size(); o += 16) {
            float r[4];
            memcpy(r, bytes.data() + o, 16);
            if (r[0] == 0.0f && r[1] == 0.0f && r[2] == -1.0f && r[3] == 0.0f) fprintf(p.blocks, " %#zx", o);
        }
        fputc('\n', p.blocks);
    }
    return id;
}

}  // namespace

bool stereo_probe_on() { return probe_dir() != nullptr; }

void stereo_probe_note_spirv(uint64_t key, size_t stage, int nvn_stage, const uint32_t* spirv, size_t words,
                             const Shader::Info& info) {
    if (!stereo_probe_on() || !spirv || !words) return;
    Probe& p = probe();
    {
        std::lock_guard lk(p.mu);
        if (!p.noted.insert(key * 8 + (stage & 7)).second) return;
    }
    stereo_probe::CbufReads r;
    const bool ok = stereo_probe::spirv_cbuf_reads(spirv, words, r);
    std::string sizes;
    char buf[48];
    for (uint32_t c = 0; c < Shader::Info::MAX_CBUFS; c++)
        if (info.constant_buffer_used_sizes[c]) snprintf(buf, sizeof buf, " c%u:%#x", c, info.constant_buffer_used_sizes[c]), sizes += buf;
    const std::string reads = !ok ? "(not SPIR-V)" : !r.named && !info.constant_buffer_descriptors.empty() ? "(no names)" : stereo_probe::describe(r);
    // (storage buffers: "<n>@c<bank>+<offset> <accessed> [dyn] [w <written> | w dyn]", n as Eden names them, the bank and
    // offset its address is read from; a table of several is "table@c<bank>+<offset> x<count>")
    std::string ssbos;
    uint32_t n = 0;
    for (const auto& d : info.storage_buffers_descriptors) {
        if (!ssbos.empty()) ssbos += "; ";
        if (d.count > 1) {
            snprintf(buf, sizeof buf, "table@c%u+%#x x%u", d.cbuf_index, d.cbuf_offset, d.count), ssbos += buf;
            continue;
        }
        snprintf(buf, sizeof buf, "%u@c%u+%#x", n, d.cbuf_index, d.cbuf_offset), ssbos += buf;
        const auto f = r.ssbo_fixed.find(n);
        if (f != r.ssbo_fixed.end()) ssbos += " " + stereo_probe::ranges(f->second);
        if (r.ssbo_dynamic.count(n)) ssbos += " dyn";
        const auto w = r.ssbo_written.find(n);
        if (w != r.ssbo_written.end()) ssbos += " w " + stereo_probe::ranges(w->second);
        if (r.ssbo_dynamic_written.count(n)) ssbos += " w dyn";
        n += d.count;
    }
    std::lock_guard lk(p.mu);
    if (p.programs)
        fprintf(p.programs, "%016llx %zu %d | %s |%s | %s | %s\n", (unsigned long long)key, stage, nvn_stage, reads.c_str(),
                sizes.c_str(), writes_memory(info) ? "writes" : "-", ssbos.c_str());
}

void stereo_probe_work(const NvnState& s, const Program& prog, const char* kind, uint32_t width, uint32_t height) {
    if (!stereo_probe_on()) return;
    Probe& p = probe();
    std::lock_guard lk(p.mu);
    if (!capturing(p, texture_frame_no())) return;
    const bool compute = !strcmp(kind, "dispatch") || !strcmp(kind, "indirect");
    (compute ? p.dispatches : p.draws)++;
    std::string line;
    char buf[160];
    snprintf(buf, sizeof buf, "%llu %u %s %016llx %ux%u |", (unsigned long long)p.frame, p.seq++, kind,
             (unsigned long long)prog.key, width, height);
    line += buf;
    for (const Stage& st : prog.stages) {
        const int ns = st.nvn_stage;
        if (ns < 0 || ns >= kNvnStages) continue;
        snprintf(buf, sizeof buf, " s%d%s", ns, writes_memory(st.info) ? " w" : "");
        line += buf;
        for (int b = 0; b < 16; b++) {
            // (graphics: the bindings the stage reads, c(b + 3); compute: every bound one, as c0's storage buffers may point into
            // any of them)
            const bool reads = compute ? s.ubo[ns][b].addr != 0
                                       : b + 3 < (int)Shader::Info::MAX_CBUFS && st.info.constant_buffer_used_sizes[b + 3] != 0;
            if (!reads) continue;
            const uint64_t id = block_id(p, s, ns, b);
            snprintf(buf, sizeof buf, " b%d=%#llx+%#llx%s:%016llx", b, (unsigned long long)s.ubo[ns][b].addr,
                     (unsigned long long)s.ubo[ns][b].size, "", (unsigned long long)id);   // (no inline blocks in Longshot)
            line += buf;
        }
    }
    // (a dispatch's storage buffers whose address is in c0, matched to its bound uniform blocks: x<n>=b<binding>+<offset into
    // the block>, so programs.txt's accesses of ssbo<n> are that block's words)
    if (compute && !prog.stages.empty()) {
        uint32_t n = 0;
        for (const auto& d : prog.stages[0].info.storage_buffers_descriptors) {
            if (d.count == 1 && d.cbuf_index == 0) {
                const uint64_t addr = (uint64_t)driver_bank_word(s, 0, 5, d.cbuf_offset) |
                                      (uint64_t)driver_bank_word(s, 0, 5, d.cbuf_offset + 4) << 32;
                for (int b = 0; addr && b < 16; b++) {
                    const nvn_p_bind_buf& u = s.ubo[5][b];
                    if (u.addr && addr >= u.addr && addr < u.addr + u.size) {
                        snprintf(buf, sizeof buf, " x%u=b%d+%#llx", n, b, (unsigned long long)(addr - u.addr));
                        line += buf;
                        break;
                    }
                }
            }
            n += d.count;
        }
    }
    line += '\n';
    fputs(line.c_str(), p.work);
}

}  // namespace mkwvk
