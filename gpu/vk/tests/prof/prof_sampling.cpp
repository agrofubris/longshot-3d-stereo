// The per-draw phase timers (PROF_HOT, vk_internal.h, cut) time one draw in eight on a fake clock: a nested phase never reads
// more than the one around it, a slow path (PROF / PROF_EXACT) counts once as it is, the totals stay true; ALL
// (RX_VK_PROF_ALL=1) or prof_full times every scope exactly.
#include "check.h"
#include <atomic>
#include <cstring>
#include <random>
#include <string>
static int64_t now_ns, clock_reads;
namespace mkwvk {
enum ProfPhase { PROF_SUBMIT, PROF_PRESENT, PROF_DRAW, PROF_DESC, PROF_TEXGET, PROF_UPLOAD, PROF_PIPE, PROF_PROGRAM,
                 PROF_CMDS, PROF_DISPATCH, PROF_MEMSYNC, PROF_QSUBMIT, PROF_SLOTWAIT, PROF_COUNT };
int64_t prof_ns[PROF_COUNT];
inline int64_t prof_now() { return clock_reads++, now_ns; }
#include "cut/prof_scopes.inc"
#define PROF_EXACT() ::mkwvk::ProfScope prof_scope_exact(-1)   // (the header's last line)
using namespace mkwvk;

// (stereo port: the right eye's CPU costs, the frame trace's stereo columns, vk_replay.cpp; the timing frame chosen by the
// A/B switch host->ab_value, stereo 3D on)
#include <array>
#include <cstdio>
static int timing_mode = 1;
static bool stereo_eyes_mode() { return true; }
static const struct {
    int (*ab_value)(const char*, int);
} test_host{[](const char*, int) { return timing_mode; }}, *host = &test_host;
#include "cut/stereo_uniform_time.inc"
;
#include "cut/stereo_cpu_timing.inc"
#include "cut/stereo_cpu_sample.inc"

static int64_t truth[PROF_COUNT];
struct Truth {
    int phase;
    int64_t t0 = now_ns;
    explicit Truth(int p) : phase(p) {}
    ~Truth() { truth[phase] += now_ns - t0; }
};
static std::mt19937_64 work(12345);
static int64_t cheap() { return 300 + (int64_t)(work() % 4000); }
static bool rare(int in) { return work() % in == 0; }
struct Draw { int64_t d[PROF_COUNT]; int k; bool slow; int64_t exact; };
static void slow(Draw& r, int64_t ns) { PROF_EXACT(); now_ns += ns, r.exact += ns, r.slow = true; }
static Draw draw() {   // as vk_draw.cpp's draw() nests its phases
    int64_t before[PROF_COUNT];
    std::memcpy(before, prof_ns, sizeof before);
    Draw r{};
    {
        PROF_HOT(PROF_DRAW);
        Truth t(PROF_DRAW);
        now_ns += cheap();
        if (rare(200)) slow(r, 5000000);
        {
            PROF_HOT(PROF_PROGRAM);
            Truth tp(PROF_PROGRAM);
            now_ns += cheap();
            if (rare(500)) slow(r, 15000000);   // (a translation)
        }
        {
            PROF_HOT(PROF_PIPE);
            Truth tp(PROF_PIPE);
            now_ns += cheap();
            if (rare(300)) slow(r, 20000000);   // (a pipeline made)
        }
        if (!rare(3)) {
            PROF_HOT(PROF_DESC);
            Truth td(PROF_DESC);
            now_ns += cheap();
            for (int i = 0, n = (int)(work() % 4); i < n; i++) {
                PROF_HOT(PROF_TEXGET);
                Truth tt(PROF_TEXGET);
                now_ns += cheap() / 4;
                if (rare(400)) {   // (create, then upload)
                    PROF_EXACT();
                    now_ns += 3000000;
                    PROF(PROF_UPLOAD);
                    Truth tu(PROF_UPLOAD);
                    now_ns += 7000000;
                    r.exact += 10000000, r.slow = true;
                }
            }
        }
        PROF_HOT(PROF_CMDS);
        Truth tc(PROF_CMDS);
        now_ns += cheap();
        r.k = prof_t.k;
    }
    CHECK(prof_t.open == 0);
    for (int i = 0; i < PROF_COUNT; i++) r.d[i] = prof_ns[i] - before[i];
    return r;
}
static void reset() { std::memset(prof_ns, 0, sizeof prof_ns), std::memset(truth, 0, sizeof truth), clock_reads = 0; }
static bool exact() {
    for (int p = 0; p < PROF_COUNT; p++)
        if (prof_ns[p] != truth[p]) return false;
    return true;
}

TEST_CASE("one draw in eight timed, nested phases bounded, slow paths once, totals true") {
    const int n = 400000;
    int64_t slow_unsampled = 0, sampled = 0;
    bool bounded = true, slow_once = true, weighed = true, whole = true;   // (one CHECK each, not one a draw)
    reset();
    for (int i = 0; i < n; i++) {
        int64_t t[PROF_COUNT];
        std::memcpy(t, truth, sizeof t);
        const Draw r = draw();
        bounded &= (ALL ? r.k == 1 : (r.k == 0 || r.k == 8)) &&
                   r.d[PROF_PROGRAM] + r.d[PROF_PIPE] + r.d[PROF_DESC] + r.d[PROF_CMDS] <= r.d[PROF_DRAW] &&
                   r.d[PROF_TEXGET] <= r.d[PROF_DESC] && r.d[PROF_UPLOAD] <= r.d[PROF_TEXGET] &&
                   r.d[PROF_UPLOAD] == truth[PROF_UPLOAD] - t[PROF_UPLOAD];
        sampled += r.k != 0;
        if (r.k == 0) {   // only the slow paths, once and as they are
            slow_unsampled += r.slow;
            slow_once &= r.d[PROF_DRAW] == r.exact;
            for (int p : {PROF_PROGRAM, PROF_PIPE, PROF_DESC, PROF_TEXGET, PROF_CMDS}) slow_once &= r.d[p] % 1000000 == 0;
        }
        if (r.k == 8) weighed &= r.d[PROF_DRAW] == (truth[PROF_DRAW] - t[PROF_DRAW] - r.exact) * 8 + r.exact;
        if (r.k == 1)
            for (int p = 0; p < PROF_COUNT; p++) whole &= r.d[p] == truth[p] - t[p];
    }
    CHECK(bounded);
    CHECK(slow_once);
    CHECK(weighed);
    CHECK(whole);
    if (ALL) {
        CHECK(sampled == n);
        CHECK(exact());
        return;
    }
    CHECK(slow_unsampled > 1000);
    CHECK((sampled > n / 8 * 0.95 && sampled < n / 8 * 1.05));
    for (int p : {PROF_DRAW, PROF_PROGRAM, PROF_PIPE, PROF_DESC, PROF_TEXGET, PROF_CMDS}) {
        CAPTURE(p);
        const double e = (double)prof_ns[p] / (double)truth[p] - 1.0;
        CHECK((e > -0.02 && e < 0.02));   // unbiased within 2%
    }
    const int64_t reads = clock_reads;
    prof_full++;   // (as RX_VK_BENCH sets it: every scope exact, about eight times the reads)
    reset();
    bool all_one = true;
    for (int i = 0; i < n; i++) all_one &= draw().k == 1;
    CHECK(all_one);
    CHECK(exact());
    prof_full--;
    CHECK(reads * 4 < clock_reads);
}

TEST_CASE("stereo: the right eye's CPU costs, one row of the frame trace's stereo columns, a frame measured whole") {
    std::memset(prof_ns, 0, sizeof prof_ns);
    timing_mode = 1;
    prof_ns[PROF_DESC] = 9000000;   // (a prior frame without the measurement)
    CHECK((read_stereo_cpu().time.segments == 0 && stereo_cpu_timing_frame));
    prof_ns[PROF_DESC] += 5000000;
    prof_ns[PROF_PROGRAM] += 2000000;
    prof_ns[PROF_PIPE] += 600000;
    prof_ns[PROF_CMDS] += 4000000;
    stereo_cpu_time = {{2000000, 750000, 200000, 1500000}, 5500000, 4800000, 120};
    stereo_uniform_time[0] = {1200000, 400000};
    stereo_uniform_time[1] = {700000, 500000};
    timing_mode = 0;
    const StereoCpuSample sample = read_stereo_cpu();
    CHECK(!stereo_cpu_timing_frame);
    FILE* csv = std::tmpfile();
    REQUIRE(csv);
    write_stereo_cpu(csv, sample);
    std::rewind(csv);
    char row[256]{};
    CHECK(std::fgets(row, sizeof row, csv));
    CHECK(std::string(row) == ",120,3.000,1.600,0.400,1.250,0.400,2.500,2.000,1.200,0.500,0.750,0.200,1.500,5.500,4.800\n");
    std::fclose(csv);
    CHECK((!stereo_uniform_time[0].full && !stereo_uniform_time[1].delta));
    prof_ns[PROF_DESC] += 6000000;
    CHECK(read_stereo_cpu().left[0] == 0);
    std::memset(prof_ns, 0, sizeof prof_ns);
}

TEST_CASE("stereo: a nested sample (the eyes' uniforms) weighs as the draw around it, and reads no clock outside one") {
    int64_t measured = 0;
    {
        ProfNestedSample outside(&measured);
        now_ns += 100;
    }
    CHECK(measured == 0);
    const int64_t before = clock_reads;
    {
        ProfNestedSample disabled(nullptr);
        now_ns += 100;
    }
    CHECK(clock_reads == before);
    for (int weight : {0, 1, 8}) {
        CAPTURE(weight);
        prof_t.open = 1;
        prof_t.k = weight;
        const int64_t first = measured;
        {
            ProfNestedSample uniforms(&measured);
            now_ns += 100;
            { PROF_EXACT(); now_ns += 60; }
        }
        CHECK(measured - first == 100 * weight + 60);
        prof_t.open = 0;
    }
}
