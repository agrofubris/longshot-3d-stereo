"""Game-free checks for RX_VK_STEREO_PAIR_COUNT (gpu/vk/stereo_pair_count.h) and RX_VK_STEREO_RIGHT_DESC_MEMO."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block  # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]

VK_STATE_STUB = r"""#pragma once
#include <cstdint>
namespace mkwvk {
constexpr int kNvnStages = 8;
struct nvn_p_bind_buf { uint64_t addr = 0; uint64_t size = 0; };
struct NvnState {
    nvn_p_bind_buf ubo[kNvnStages][16]{};
    nvn_p_bind_buf ssbo[kNvnStages][16]{};
    uint64_t tex[kNvnStages][128]{};
    uint64_t samp[kNvnStages][128]{};
    uint64_t img[kNvnStages][32]{};
    uint32_t grid[4]{};
    uint8_t cs_push[256]{};
    uint32_t cs_push_n = 0;
};
}
"""

VK_INTERNAL_STUB = r"""#pragma once
#include <cstdint>
using VkSampler = uint64_t;
using VkImageView = uint64_t;
using VkBuffer = uint64_t;
using VkDeviceAddress = uint64_t;
constexpr uint64_t VK_NULL_HANDLE = 0;
struct BufferRef {
    VkBuffer buffer = VK_NULL_HANDLE;
    uint64_t offset = 0, size = 0;
    VkDeviceAddress address = 0;
    explicit operator bool() const { return buffer != VK_NULL_HANDLE; }
};
enum VkImageViewType {
    VK_IMAGE_VIEW_TYPE_1D = 0,
    VK_IMAGE_VIEW_TYPE_2D = 1,
    VK_IMAGE_VIEW_TYPE_3D = 2,
    VK_IMAGE_VIEW_TYPE_CUBE = 3,
    VK_IMAGE_VIEW_TYPE_1D_ARRAY = 4,
    VK_IMAGE_VIEW_TYPE_2D_ARRAY = 5,
    VK_IMAGE_VIEW_TYPE_CUBE_ARRAY = 6,
};
enum VkImageLayout {
    VK_IMAGE_LAYOUT_GENERAL = 1,
    VK_IMAGE_LAYOUT_DEPTH_STENCIL_READ_ONLY_OPTIMAL = 4,
};
struct VkDescriptorImageInfo {
    VkSampler sampler;
    VkImageView imageView;
    VkImageLayout imageLayout;
};
"""

VK_SHADER_STUB = r"""#pragma once
#include <cstdint>
#include "vk_state.h"
namespace Shader {
struct TextureDescriptor {
    uint32_t handle_program = ~0U;
    uint32_t cbuf_index = 2;
    uint32_t cbuf_offset = 0;
    uint32_t size_shift = 2;
    bool has_secondary = false;
    uint32_t secondary_cbuf_index = 2;
    uint32_t secondary_cbuf_offset = 0;
    uint32_t shift_left = 0;
    uint32_t secondary_shift_left = 0;
    bool is_depth = false;
    uint32_t count = 1;
    bool shift_single_word = false;
};
}
namespace mkwvk { struct Stage { int nvn_stage = 0; }; }
"""

VK_TEXTURE_STUB = r"""#pragma once
#include <cstdint>
namespace mkwvk {
struct Texture {
    uint32_t id = 0;
    bool gpu_written = false;
    bool depth = false;
    uint32_t levels = 1;
};
}
"""

HARNESS = r"""#include <cstdio>
#include <cstdlib>
#include <memory>
#include "stereo_pair_count.h"
#include "tex_desc_memo.h"

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::exit(1); } } while (0)

using namespace mkwvk;

static stereo_pair::DrawRecord make_rec(const void* op, uint64_t prog, uint64_t pipe) {
    stereo_pair::DrawRecord r;
    r.op = op;
    r.prog_key = prog;
    r.pipe = pipe;
    r.non_twin_tex_hash = 0x1111;
    r.non_twin_tex_count = 3;
    r.twin_tex_hash = 0x2222;
    r.twin_tex_count = 1;
    r.storage_hash = 0x3333;
    r.storage_count = 2;
    r.draw_sig_hash = 0x4444;
    r.ubos = {
        {0, 0x1000, 0x0, 0x100, false},
        {1, 0x2000, 0x40, 0x180, false},
    };
    return r;
}

static void test_pair_classifier() {
    const int op0 = 0, op1 = 1, op2 = 2, op3 = 3, op5 = 5;

    // 1. Exact match except camera-patched UBO -> kOnlyViewsAndCam
    auto l0 = make_rec(&op0, 0xaaa, 0xbbb);
    auto r0 = make_rec(&op0, 0xaaa, 0xbbb);
    r0.ubos[1].buffer = 0x9999;
    r0.ubos[1].offset = 0x500;
    r0.ubos[1].cam_patched = true;
    CHECK(stereo_pair::classify_pair(l0, r0) == stereo_pair::kOnlyViewsAndCam);

    // 2. Non-camera UBO differs -> kSameNonTwinTexStorage
    auto r1 = make_rec(&op1, 0xaaa, 0xbbb);
    r1.ubos[0].offset = 0x80;
    CHECK(stereo_pair::classify_pair(l0, r1) == stereo_pair::kSameNonTwinTexStorage);

    // 3. Draw params differ -> kSameNonTwinTexStorage
    auto r1b = make_rec(&op1, 0xaaa, 0xbbb);
    r1b.draw_sig_hash = 0x5555;
    CHECK(stereo_pair::classify_pair(l0, r1b) == stereo_pair::kSameNonTwinTexStorage);

    // 4. Non-twin texture differs -> kSameProgPipe
    auto r2 = make_rec(&op2, 0xaaa, 0xbbb);
    r2.non_twin_tex_hash = 0x9999;
    CHECK(stereo_pair::classify_pair(l0, r2) == stereo_pair::kSameProgPipe);

    // 5. Storage differs -> kSameProgPipe
    auto r2b = make_rec(&op2, 0xaaa, 0xbbb);
    r2b.storage_hash = 0x8888;
    CHECK(stereo_pair::classify_pair(l0, r2b) == stereo_pair::kSameProgPipe);

    // 6. Different program or pipeline -> kNoMatch
    auto r3 = make_rec(&op3, 0xccc, 0xbbb);
    CHECK(stereo_pair::classify_pair(l0, r3) == stereo_pair::kNoMatch);
    auto r3b = make_rec(&op3, 0xaaa, 0xddd);
    CHECK(stereo_pair::classify_pair(l0, r3b) == stereo_pair::kNoMatch);

    // 7. Segment tracker: late-open adoption, skipped draw handling, timing sums
    stereo_pair::Tracker tr;
    tr.on_left_draw(make_rec(&op0, 0x10, 0x20));
    tr.on_segment_open(&op0, true); // late open adopts op0
    tr.on_left_draw(make_rec(&op1, 0x10, 0x20)); // skipped on right
    tr.on_left_draw(make_rec(&op2, 0x10, 0x20));
    tr.on_segment_right_begin();

    auto rr0 = make_rec(&op0, 0x10, 0x20);
    rr0.ubos[1].buffer = 0x7777;
    rr0.ubos[1].cam_patched = true;
    CHECK(tr.on_right_draw(rr0, {100, 200, 300, 400}) == stereo_pair::kOnlyViewsAndCam);

    auto rr2 = make_rec(&op2, 0x10, 0x20);
    rr2.storage_hash = 0x7777;
    CHECK(tr.on_right_draw(rr2, {10, 20, 30, 40}) == stereo_pair::kSameProgPipe);

    auto rr5 = make_rec(&op5, 0x10, 0x20); // never seen on left
    CHECK(tr.on_right_draw(rr5, {5, 6, 7, 8}) == stereo_pair::kNoMatch);

    CHECK(tr.groups[stereo_pair::kOnlyViewsAndCam].draws == 1);
    CHECK(tr.groups[stereo_pair::kOnlyViewsAndCam].desc_ns == 100);
    CHECK(tr.groups[stereo_pair::kOnlyViewsAndCam].prog_ns == 200);
    CHECK(tr.groups[stereo_pair::kOnlyViewsAndCam].pipe_ns == 300);
    CHECK(tr.groups[stereo_pair::kOnlyViewsAndCam].cmds_ns == 400);
    CHECK(tr.groups[stereo_pair::kSameProgPipe].draws == 1);
    CHECK(tr.groups[stereo_pair::kSameProgPipe].sum_ns() == 100);
    CHECK(tr.groups[stereo_pair::kNoMatch].draws == 1);
    CHECK(tr.groups[stereo_pair::kNoMatch].sum_ns() == 26);

    tr.on_segment_close();
    tr.reset_period();
    CHECK(tr.groups[stereo_pair::kOnlyViewsAndCam].draws == 0);
}

static void test_right_eye_memo_isolation() {
    auto left_p = std::make_unique<tex_desc_memo::State>();
    auto right_p = std::make_unique<tex_desc_memo::State>();
    tex_desc_memo::State& left = *left_p;
    tex_desc_memo::State& right = *right_p;
    auto slot_ver = [](int) -> uint32_t { return 1; };
    auto still_ok = [](uint32_t, uint64_t, uint64_t) -> bool { return true; };
    auto zsamp = [](bool) -> VkSampler { return 0x100; };
    auto touch = [](tex_desc_memo::State&, tex_desc_memo::Entry&, uint32_t, bool) {};

    tex_desc_memo::sync_generations(left, 1, 1, slot_ver, true);
    tex_desc_memo::sync_generations(right, 1, 1, slot_ver, true);
    left.pack_gen = 1; left.twins_gen = 0;
    right.pack_gen = 1; right.twins_gen = 10;

    Texture tex_left{42, true, true, 1};
    const uint32_t h = 0x0010002Au;

    // Left stores left view with depth_ro=true (DEPTH_STENCIL_READ_ONLY_OPTIMAL)
    tex_desc_memo::store(left, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 0x200, 0xAAAA, &tex_left, true, 1, 1, 1);
    // Right stores twin view with depth_ro=false (GENERAL, no depth_tex)
    tex_desc_memo::store(right, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 0x200, 0xBBBB, &tex_left, false, 1, 1, 1);

    tex_desc_memo::HitResult hl{}, hr{};
    CHECK(tex_desc_memo::lookup(left, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hl, still_ok, zsamp, touch, slot_ver));
    CHECK(tex_desc_memo::lookup(right, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hr, still_ok, zsamp, touch, slot_ver));
    CHECK(hl.img.imageView == 0xAAAA && hl.img.imageLayout == VK_IMAGE_LAYOUT_DEPTH_STENCIL_READ_ONLY_OPTIMAL && hl.depth_tex == &tex_left);
    CHECK(hr.img.imageView == 0xBBBB && hr.img.imageLayout == VK_IMAGE_LAYOUT_GENERAL && hr.depth_tex == nullptr && hr.tex == &tex_left);

    // twins_gen change wipes right memo but leaves left intact
    const uint64_t new_twins_gen = 11;
    if (right.twins_gen != new_twins_gen) {
        tex_desc_memo::sync_generations_slow(right, 1, 1, slot_ver);
        right.twins_gen = new_twins_gen;
    }
    CHECK(!tex_desc_memo::lookup(right, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hr, still_ok, zsamp, touch, slot_ver));
    CHECK(tex_desc_memo::lookup(left, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hl, still_ok, zsamp, touch, slot_ver));

    // SSBO memo isolation and bind_stamp invalidation
    BufferRef b_left{0x101, 0x10, 0x100, 0}, b_right{0x202, 0x20, 0x100, 0}, out{};
    tex_desc_memo::ssbo_store(left, 0x4000, 0x100, 5, b_left);
    tex_desc_memo::ssbo_store(right, 0x4000, 0x100, 5, b_right);
    CHECK(tex_desc_memo::ssbo_lookup(left, 0x4000, 0x100, 5, out) && out.buffer == 0x101);
    CHECK(tex_desc_memo::ssbo_lookup(right, 0x4000, 0x100, 5, out) && out.buffer == 0x202);
    CHECK(!tex_desc_memo::ssbo_lookup(right, 0x4000, 0x100, 6, out)); // bind_stamp changed
}

int main() {
    test_pair_classifier();
    test_right_eye_memo_isolation();
    std::printf("PASS: stereo_pair_count and right-eye tex_desc_memo isolation/invalidation\n");
    return 0;
}
"""


def fail(msg):
    raise SystemExit("FAIL: " + msg)


def source_checks(src):
    sw = (src / "gpu/vk/switches.def").read_text(encoding="utf-8")
    for name in ("RX_VK_STEREO_PAIR_COUNT", "RX_VK_STEREO_RIGHT_DESC_MEMO"):
        if f"SW({name}," not in sw:
            fail(f"gpu/vk/switches.def missing {name}")
    draw = (src / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    for needle in (
        '#include "stereo_pair_count.h"',
        "stereo_right_desc_memo_tls",
        "stereo_eyes_twins_gen()",
        'host->ab_value("RX_VK_STEREO_RIGHT_DESC_MEMO"',
        "stereo_pair_segment_open",
        "stereo_pair_frame_end",
    ):
        if needle not in draw:
            fail(f"vk_draw.cpp missing {needle}")
    replay = (src / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    for needle in ("stereo_pair_segment_open(p, late_open)", "stereo_pair_segment_right_begin()",
                   "stereo_pair_segment_close()", "stereo_pair_frame_end()"):
        if needle not in replay:
            fail(f"vk_replay.cpp missing {needle}")
    main_cpp = (src / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8")
    if "stereo_right_desc_memo_close();" not in main_cpp or "stereo_pair_close();" not in main_cpp:
        fail("vk_main.cpp missing close hooks")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default=os.environ.get("CXX", "clang++"))
    p.add_argument("--source", type=Path, default=ROOT)
    args = p.parse_args()
    cxx = shutil.which(args.cxx)
    if not cxx:
        fail("C++ compiler not found: " + args.cxx)
    source_checks(args.source)
    with tempfile.TemporaryDirectory(prefix="longshot-stereo-pair-") as folder:
        tmp = Path(folder)
        (tmp / "vk_state.h").write_text(VK_STATE_STUB, encoding="utf-8")
        (tmp / "vk_internal.h").write_text(VK_INTERNAL_STUB, encoding="utf-8")
        (tmp / "vk_shader.h").write_text(VK_SHADER_STUB, encoding="utf-8")
        (tmp / "vk_texture.h").write_text(VK_TEXTURE_STUB, encoding="utf-8")
        (tmp / "stereo_pair_count.h").write_text((args.source / "gpu/vk/stereo_pair_count.h").read_text(encoding="utf-8"), encoding="utf-8")
        (tmp / "tex_desc_memo.h").write_text((args.source / "gpu/vk/tex_desc_memo.h").read_text(encoding="utf-8"), encoding="utf-8")
        cpp = tmp / "test.cpp"
        cpp.write_text(HARNESS, encoding="utf-8")
        exe = tmp / ("test.exe" if os.name == "nt" else "test")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        r = subprocess.run([cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-I" + str(tmp), str(cpp), "-o", str(exe)],
                           capture_output=True, text=True, timeout=120, creationflags=flags)
        if r.returncode:
            fail("compile failed:\n" + r.stdout + r.stderr)
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60, creationflags=flags)
        if r.returncode:
            fail("test failed:\n" + r.stdout + r.stderr)
        print(r.stdout.strip())


if __name__ == "__main__":
    main()
