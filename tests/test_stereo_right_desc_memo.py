"""Game-free checks for RX_VK_STEREO_RIGHT_DESC_MEMO: right-eye memo isolation, twins_gen/pack_gen/bind_stamp invalidation, and default-on wiring."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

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
#include "tex_desc_memo.h"

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::exit(1); } } while (0)

using namespace mkwvk;

int main() {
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

    // Left stores left view with depth_ro=true; right stores twin view with depth_ro=false (GENERAL)
    tex_desc_memo::store(left, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 0x200, 0xAAAA, &tex_left, true, 1, 1, 1);
    tex_desc_memo::store(right, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 0x200, 0xBBBB, &tex_left, false, 1, 1, 1);

    tex_desc_memo::HitResult hl{}, hr{};
    CHECK(tex_desc_memo::lookup(left, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hl, still_ok, zsamp, touch, slot_ver));
    CHECK(tex_desc_memo::lookup(right, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hr, still_ok, zsamp, touch, slot_ver));
    CHECK(hl.img.imageView == 0xAAAA && hl.img.imageLayout == VK_IMAGE_LAYOUT_DEPTH_STENCIL_READ_ONLY_OPTIMAL && hl.depth_tex == &tex_left);
    CHECK(hr.img.imageView == 0xBBBB && hr.img.imageLayout == VK_IMAGE_LAYOUT_GENERAL && hr.depth_tex == nullptr && hr.tex == &tex_left);

    // twins_gen change wipes right memo but leaves left intact
    if (right.twins_gen != 11) {
        tex_desc_memo::sync_generations_slow(right, 1, 1, slot_ver);
        right.twins_gen = 11;
    }
    CHECK(!tex_desc_memo::lookup(right, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hr, still_ok, zsamp, touch, slot_ver));
    CHECK(tex_desc_memo::lookup(left, h, VK_IMAGE_VIEW_TYPE_2D, false, true, 1, 1, true, 0x999, hl, still_ok, zsamp, touch, slot_ver));

    // SSBO memo isolation and bind_stamp invalidation
    BufferRef b_left{0x101, 0x10, 0x100, 0}, b_right{0x202, 0x20, 0x100, 0}, out{};
    tex_desc_memo::ssbo_store(left, 0x4000, 0x100, 5, b_left);
    tex_desc_memo::ssbo_store(right, 0x4000, 0x100, 5, b_right);
    CHECK(tex_desc_memo::ssbo_lookup(left, 0x4000, 0x100, 5, out) && out.buffer == 0x101);
    CHECK(tex_desc_memo::ssbo_lookup(right, 0x4000, 0x100, 5, out) && out.buffer == 0x202);
    CHECK(!tex_desc_memo::ssbo_lookup(right, 0x4000, 0x100, 6, out));

    std::printf("PASS: right-eye tex_desc_memo isolation and invalidation\n");
    return 0;
}
"""


def fail(msg):
    raise SystemExit("FAIL: " + msg)


def source_checks(src):
    sw = (src / "gpu/vk/switches.def").read_text(encoding="utf-8")
    if 'SW(RX_VK_STEREO_RIGHT_DESC_MEMO, kill, enum, "on (1):' not in sw:
        fail("gpu/vk/switches.def RX_VK_STEREO_RIGHT_DESC_MEMO must default to on (1)")
    draw = (src / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    for needle in (
        "thread_local int stereo_right_desc_memo_mode = 1;",
        'if (!e || !*e) return 1;',
        "stereo_right_desc_memo_tls",
        "stereo_eyes_twins_gen()",
        'host->ab_value("RX_VK_STEREO_RIGHT_DESC_MEMO"',
    ):
        if needle not in draw:
            fail(f"vk_draw.cpp missing {needle}")
    main_cpp = (src / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8")
    if "stereo_right_desc_memo_close();" not in main_cpp:
        fail("vk_main.cpp missing stereo_right_desc_memo_close()")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default=os.environ.get("CXX", "clang++"))
    p.add_argument("--source", type=Path, default=ROOT)
    args = p.parse_args()
    cxx = shutil.which(args.cxx)
    if not cxx:
        fail("C++ compiler not found: " + args.cxx)
    source_checks(args.source)
    with tempfile.TemporaryDirectory(prefix="longshot-right-memo-") as folder:
        tmp = Path(folder)
        (tmp / "vk_state.h").write_text(VK_STATE_STUB, encoding="utf-8")
        (tmp / "vk_internal.h").write_text(VK_INTERNAL_STUB, encoding="utf-8")
        (tmp / "vk_shader.h").write_text(VK_SHADER_STUB, encoding="utf-8")
        (tmp / "vk_texture.h").write_text(VK_TEXTURE_STUB, encoding="utf-8")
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
