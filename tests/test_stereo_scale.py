"""Game-free checks for stereo's packing filter (gpu/vk/shaders/stereo_scale.comp, vk_stereo_eyes.cpp pack_scale): the shader
itself, its body compiled as C++ over a few types, run over whole pictures. An eye's picture that keeps its size comes out
texel for texel; one that grows as the window's crop makes it (1805 of 1920 columns) keeps its ramps straight, keeps more
of its finest detail than the linear blit it replaced, and never leaves the range of the texels around a place (no halo on
the HUD's edges); one that shrinks is the linear blit; nothing outside the part shown is read nor outside its place
written. And where it stands: both eyes of every split mode through the same call, the game's own network in both eyes.

python -I -B tests/test_stereo_scale.py [--cxx c++]
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"

TEST = r"""
#include "stereo_pack.h"
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <vector>
struct ivec2 { int x, y; ivec2(int a) : x(a), y(a) {} ivec2(int a, int b) : x(a), y(b) {} template <class V> explicit ivec2(const V& v) : x((int)v.x), y((int)v.y) {} };
struct uvec3 { unsigned x, y, z; ivec2 xy() const { return {(int)x, (int)y}; } };
struct bvec2 { bool x, y; };
struct vec2 { float x, y; vec2(float a, float b) : x(a), y(b) {} vec2(ivec2 v) : x((float)v.x), y((float)v.y) {} };
struct vec4 { float v[4]; vec4(float a) : v{a, a, a, a} {} vec4(float a, float b, float c, float d) : v{a, b, c, d} {}
    float& operator[](int i) { return v[i]; } float operator[](int i) const { return v[i]; } };
static ivec2 operator+(ivec2 a, ivec2 b) { return {a.x + b.x, a.y + b.y}; }
static ivec2 operator-(ivec2 a, int b) { return {a.x - b, a.y - b}; }
static vec2 operator+(vec2 a, float b) { return {a.x + b, a.y + b}; }
static vec2 operator-(vec2 a, float b) { return {a.x - b, a.y - b}; }
static vec2 operator-(vec2 a, vec2 b) { return {a.x - b.x, a.y - b.y}; }
static vec2 operator*(vec2 a, vec2 b) { return {a.x * b.x, a.y * b.y}; }
static vec2 operator/(vec2 a, vec2 b) { return {a.x / b.x, a.y / b.y}; }
static vec4 operator*(float a, vec4 b) { for (float& c : b.v) c *= a; return b; }
static vec4& operator+=(vec4& a, vec4 b) { for (int i = 0; i < 4; i++) a.v[i] += b.v[i]; return a; }
static vec2 floor(vec2 a) { return {std::floor(a.x), std::floor(a.y)}; }
static ivec2 clamp(ivec2 p, ivec2 a, ivec2 b) { return {std::clamp(p.x, a.x, b.x), std::clamp(p.y, a.y, b.y)}; }
static vec4 min(vec4 a, vec4 b) { for (int i = 0; i < 4; i++) a.v[i] = std::min(a.v[i], b.v[i]); return a; }
static vec4 max(vec4 a, vec4 b) { for (int i = 0; i < 4; i++) a.v[i] = std::max(a.v[i], b.v[i]); return a; }
static vec4 clamp(vec4 a, vec4 lo, vec4 hi) { return min(max(a, lo), hi); }
static bvec2 greaterThan(ivec2 a, ivec2 b) { return {a.x > b.x, a.y > b.y}; }
static bvec2 greaterThanEqual(ivec2 a, ivec2 b) { return {a.x >= b.x, a.y >= b.y}; }
static bool any(bvec2 b) { return b.x || b.y; }

struct Picture { int w, h; std::vector<float> t; float& at(int x, int y) { return t[(size_t)y * w + x]; } };
static Picture* uSrc; static Picture* uDst;
static struct { ivec2 src_at{0}, src_size{0}, dst_at{0}, dst_size{0}; } pc;
static uvec3 gl_GlobalInvocationID;
static vec4 texelFetch(Picture* p, ivec2 a, int) {
    assert(a.x >= pc.src_at.x && a.y >= pc.src_at.y && a.x < pc.src_at.x + pc.src_size.x && a.y < pc.src_at.y + pc.src_size.y);
    return vec4(p->at(a.x, a.y));
}
static void imageStore(Picture* p, ivec2 a, vec4 c) {
    assert(a.x >= pc.dst_at.x && a.y >= pc.dst_at.y && a.x < pc.dst_at.x + pc.dst_size.x && a.y < pc.dst_at.y + pc.dst_size.y);
    p->at(a.x, a.y) = c[0];
}
namespace shader {
//SHADER//
}
// (the dispatch as pack_scale records it: whole groups of 8 x 8)
static void run(Picture& s, Picture& d, const mkwvk::StereoScale& p) {
    uSrc = &s, uDst = &d;
    pc.src_at = {p.src_at[0], p.src_at[1]}, pc.src_size = {p.src_size[0], p.src_size[1]};
    pc.dst_at = {p.dst_at[0], p.dst_at[1]}, pc.dst_size = {p.dst_size[0], p.dst_size[1]};
    for (unsigned y = 0; y < (unsigned)(p.dst_size[1] + 7) / 8 * 8; y++)
        for (unsigned x = 0; x < (unsigned)(p.dst_size[0] + 7) / 8 * 8; x++) gl_GlobalInvocationID = {x, y, 0}, shader::main_();
}
// (vkCmdBlitImage, VK_FILTER_LINEAR, inside the part shown)
static float blit(Picture& s, const mkwvk::StereoScale& p, int x, int y) {
    const float u = ((float)x + 0.5f) * (float)p.src_size[0] / (float)p.dst_size[0] - 0.5f;
    const float v = ((float)y + 0.5f) * (float)p.src_size[1] / (float)p.dst_size[1] - 0.5f;
    const int i = (int)std::floor(u), j = (int)std::floor(v);
    const float f = u - (float)i, g = v - (float)j;
    const auto t = [&](int a, int b) { return s.at(p.src_at[0] + std::clamp(a, 0, p.src_size[0] - 1), p.src_at[1] + std::clamp(b, 0, p.src_size[1] - 1)); };
    return (t(i, j) * (1 - f) + t(i + 1, j) * f) * (1 - g) + (t(i, j + 1) * (1 - f) + t(i + 1, j + 1) * f) * g;
}
static Picture make(int w, int h, float (*f)(int, int)) {
    Picture p{w, h, std::vector<float>((size_t)w * h)};
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) p.at(x, y) = f(x, y);
    return p;
}

int main() {
    using mkwvk::StereoScale;
    assert(!mkwvk::stereo_pack_grows(1920, 1080, 1920, 1080) && !mkwvk::stereo_pack_grows(1920, 1080, 960, 1080));
    assert(mkwvk::stereo_pack_grows(1805, 1016, 1920, 1080) && mkwvk::stereo_pack_grows(1805, 1016, 1920, 540));
    const auto noise = [](int x, int y) { return (float)(((unsigned)x * 73856093u ^ (unsigned)y * 19349663u) % 256u) / 255.0f; };
    {   // (the same size, at another place: each texel its own)
        Picture s = make(64, 40, noise), d = make(100, 50, [](int, int) { return -1.0f; });
        const StereoScale p{{3, 2}, {50, 30}, {40, 7}, {50, 30}};
        run(s, d, p);
        for (int y = 0; y < 50; y++)
            for (int x = 0; x < 100; x++) {
                const bool in = x >= 40 && x < 90 && y >= 7 && y < 37;
                assert(d.at(x, y) == (in ? s.at(x - 40 + 3, y - 7 + 2) : -1.0f));
            }
    }
    const StereoScale grow{{115, 32}, {1805, 1016}, {0, 0}, {1920, 1080}};   // (the left eye at an eye separation of 6 %)
    Picture d = make(1920, 1080, [](int, int) { return 0.0f; });
    {   // (a ramp stays a straight one)
        Picture s = make(1920, 1080, [](int x, int y) { return (float)x * 0.0004f + (float)y * 0.0002f; });
        run(s, d, grow);
        for (int y = 8; y < 1070; y += 53)
            for (int x = 8; x < 1910; x += 7) assert(std::fabs(d.at(x, y) - blit(s, grow, x, y)) < 2e-5f);
    }
    {   // (noise: never past the texels around; a hard edge: no halo)
        Picture s = make(1920, 1080, [](int x, int) { return x < 900 ? 0.1f : 0.9f; });
        run(s, d, grow);
        for (float t : d.t) assert(t >= 0.1f && t <= 0.9f);
        Picture n = make(1920, 1080, noise);
        run(n, d, grow);
        for (float t : d.t) assert(t >= 0.0f && t <= 1.0f);
    }
    {   // (detail two and four texels wide: more of its contrast kept than by the linear blit)
        for (int half : {1, 2}) {
            static int wide;
            wide = half;
            Picture s = make(1920, 1080, [](int x, int) { return (x / wide) & 1 ? 1.0f : 0.0f; });
            run(s, d, grow);
            double ours = 0, theirs = 0;
            for (int x = 16; x < 1900; x++) ours += std::fabs(d.at(x, 500) - 0.5), theirs += std::fabs(blit(s, grow, x, 500) - 0.5);
            std::printf("detail %d texels wide: %.3f of its contrast kept, the linear blit %.3f\n", half, ours / 942, theirs / 942);
            assert(ours > theirs * 1.02);
        }
    }
    {   // (interlaced: the width grows and the height halves. The columns the filter's, the rows the blit's)
        const StereoScale p{{115, 32}, {1805, 1016}, {0, 0}, {1920, 540}};
        Picture s = make(1920, 1080, [](int, int y) { return (float)(((unsigned)y * 73856093u) % 256u) / 255.0f; });
        Picture h = make(1920, 540, [](int, int) { return 0.0f; });
        run(s, h, p);
        for (int y = 0; y < 540; y++) assert(std::fabs(h.at(700, y) - blit(s, p, 700, y)) < 1e-4f);
    }
    std::puts("ok");
    return 0;
}
"""


def need(ok, what):
    if not ok:
        raise SystemExit("FAIL: " + what)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cxx", default="c++")
    a = p.parse_args()
    shader = (VK / "shaders" / "stereo_scale.comp").read_text(encoding="utf-8")
    body = shader[shader.index("vec4 catmull("):]
    body = re.sub(r"(?<![\w.])(\d+\.\d+|\d+e\d+)(?![\w.])", r"\1f", body).replace("1e9)", "1e9f)")
    body = body.replace("gl_GlobalInvocationID.xy", "gl_GlobalInvocationID.xy()").replace("void main()", "void main_()")
    body = body.replace("0.0f", "0.0f").replace("vec4 sum = vec4(0.0f), lo =", "vec4 sum(0.0f), lo =")
    with tempfile.TemporaryDirectory(prefix="stereo-scale-") as tmp:
        src, exe = Path(tmp) / "t.cpp", Path(tmp) / "t.exe"
        src.write_text(TEST.replace("//SHADER//", body), encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-I", str(VK), str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)

    # ---- where it stands ----
    eyes = (VK / "vk_stereo_eyes.cpp").read_text(encoding="utf-8")
    pack = block(eyes, "VkImage stereo_eyes_pack(")
    need("vkCmdBlitImage" not in pack, "an eye goes into the packed picture around pack_eye")
    need(pack.count("pack_eye(") == 6, "both eyes through pack_eye: interlaced and HDMI frame packing (one call for the two each), full side by side, the halves")
    need("pack_scale(cmd, tex, right, dst, b)" in block(eyes, "void pack_eye(") and "VK_FILTER_LINEAR" in block(eyes, "void pack_eye("),
         "pack_eye falls back on the linear blit")
    need("stereo_pack_grows(" in block(eyes, "bool pack_scale("), "the filter takes only a side that grows")
    need("pack_scale_release();" in block(eyes, "void release_twins("), "the filter's pipelines go with the twins")
    recipes = (VK / "shaders" / "recipes.toml").read_text(encoding="utf-8")
    need('name = "stereo_scale_comp"' in recipes and 'defines = ["STEREO_RGB10"]' in recipes, "both formats' shaders are built")
    # (the game's own network in both eyes: only where a device runs it, and the right eye's dispatch not stood in for)
    temporal = (VK / "vk_temporal.cpp").read_text(encoding="utf-8")
    own = block(temporal, "bool stereo_own_network(")
    need("upscale_networks_run()" in own and "ur::OFF" in own and "ur::MAKO" in own and "RX_VK_STEREO_NETWORK" in own,
         "stereo_own_network: the row's Off, the devices without the networks and the switch")
    need("static const bool wanted = [] {" in own and "static const bool wanted = upscale" not in own,
         "stereo_own_network asks the device at each call (it is asked before the device is made)")
    run = block((VK / "vk_draw.cpp").read_text(encoding="utf-8"), "bool upscale_networks_run(")
    for part in ("dev.vk12.shaderFloat16", "dev.policy.networks_left_out", "mma_software", "RX_VK_NO_F16", "RX_VK_FORCE_UPSCALE_STUB"):
        need(part in run, "upscale_networks_run asks " + part + ", as vk_shader.cpp leaves the networks out by it")
    print("ok: the packing's filter and the network in both eyes")


if __name__ == "__main__":
    main()
