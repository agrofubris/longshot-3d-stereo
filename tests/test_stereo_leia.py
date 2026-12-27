# SPDX-License-Identifier: GPL-3.0-or-later
"""The Leia SR output (stereo; gpu/vk/vk_leia.h, vk_leia.cpp, vk_leia_picture.cpp, gpu/leia/).

Stereo 3D's eighth choice, "Leia SR (eye tracking)" (mode 7, RX_VK_STEREO=leia), packs both eyes as the full pair
sbs_full makes, hands it to longshot_leia_sr.dll (an MIT module built apart with MSVC against Leia's SR SDK) and shows the
picture it weaves for an eye-tracked SR display, over the whole window. The checks, on the source:

- the mode: its name and number in the renderer's tables and parse, the row's clamp, the full pair in both of the
  packing's places; the row's eighth option in mod.toml and its text in each of the 13 strings files;
- the present: the pair handed over only in that mode, the woven picture shown in its place, through no sampled view and
  not fitted to the game's aspect again;
- the device and the close: the Win32 sharing extensions asked beside the headset's, the weaver let go beside the
  headset's close and before Streamline's early return;
- the two sides: the present's copies through vk_work.h's recorder, the Leia thread's own command buffers outside it,
  submitted under the queue's lock; the module looked for beside the game, its ABI version the header's, the shared images
  handed over to and taken back from D3D12, the weave waited for on the CPU before its copy back, HDR refused;
- the builder: the module beside the game on Windows, its licences in data/licenses; the switches' rows.
No game or GPU is needed.

python -I -B tests/test_stereo_leia.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def flat(text):
    return " ".join(text.split())


def need(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def in_order(text, steps, what):
    at = -1
    for step in steps:
        i = text.find(step, at + 1)
        if i < 0:
            raise SystemExit("FAIL: %s lacks, in order: %s" % (what, step))
        at = i


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def check_mode():
    eyes = read("gpu", "vk", "vk_stereo_eyes.cpp")
    need('kStereoModeNames[10] = {"off", "sbs", "sbs_full", "xview", "interlaced", "interlaced_reversed", "tab", "leia", "frame_packing", "headset"};' in eyes,
         "the modes' names end with leia, number 7")
    parse = flat(section(eyes, "int mode_parse() {", "\n}\n"))
    need("for (int i = 1; i < (int)std::size(kStereoModeNames); i++) if (!strcmp(e, kStereoModeNames[i])) return i;" in parse,
         "RX_VK_STEREO's words parse as their place in the names: leia as mode 7")
    need("return std::clamp(settings_start().stereo, 0, (int)std::size(kStereoModeNames) - 1); }" in eyes, "the Stereo 3D row reaches every mode, 7 too")
    need("kStereoModeNames[std::clamp(stereo_eyes_mode(), 0, (int)std::size(kStereoModeNames) - 1)]" in eyes, "the period line names mode 7")
    pack = flat(section(eyes, "VkImage stereo_eyes_pack(", "\n}\n"))
    need("const bool full_pair = mode == 2 || mode == 7 || mode == 9; uint32_t PW = full_pair ? 2 * W : W;" in pack,
         "the Leia SR pair is packed at full width (2W x H), as sbs_full")
    need("} else if (full_pair) {" in pack and "mode == 2)" not in pack.replace("mode == 2 || mode == 7 || mode == 9", ""),
         "the Leia SR pair's copy is sbs_full's, not the half-width blit")
    toml = read("game", "mods", "graphics", "mod.toml")
    need('"Interlaced (reversed)", "Top and bottom", "Leia SR (eye tracking)", "HDMI frame packing", "VR Headset"]' in toml, "the row's eighth option")
    strings = ROOT / "game" / "mods" / "menu" / "strings"
    files = sorted(strings.glob("*.json"))
    need(len(files) == 13, "13 strings files")
    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        v = d.get("Leia SR (eye tracking)")
        need(isinstance(v, str) and v.startswith("Leia SR") and v != "Leia SR (eye tracking)",
             "%s: the option's text, Leia SR kept" % f.name)


def check_present():
    replay = read("gpu", "vk", "vk_replay.cpp")
    do = flat(section(replay, "void do_present(const nvn_tex* t, const int crop[4], uint64_t native_generation = 0) {",
                      "\n}\n"))
    in_order(do, ["VkImage packed = tex && stereo_eyes_mode() ?",
                  "const VkImage woven = packed && leia::wanted() ? leia::present(r.cmd, packed, packed_w, packed_h, value, "
                  "&woven_w, &woven_h) : VK_NULL_HANDLE;",
                  "if (woven) packed = woven, packed_w = woven_w, packed_h = woven_h;",
                  "if (packed) { src = packed, sw = packed_w, sh = packed_h;",
                  "if (tex && !dev.offscreen && (direct_scale || hudless_view)) {",
                  "if (woven) direct_view = VK_NULL_HANDLE, direct_scale = false, source_srgb = false;"],
             "do_present (the pair handed over in the Leia SR mode, the woven picture shown, copied as it is)")
    pres = flat(section(replay, "bool source_srgb, bool allow_scale, OutputTrialSource trial, VkFormat framegen_format) {",
                        "\n}\n"))
    need("const PresentAspect aspect{src && !leia::fills_window(src) && stereo_eyes_mode() != 8 && host && host->aspect_ratio ? host->aspect_ratio() * (stereo_eyes_mode() == 2 ? 2.0f : 1.0f) : 0.0f};"
         in pres, "the woven picture fills the window, the game's aspect not applied to it again")


def check_device_and_close():
    main = flat(read("gpu", "vk", "vk_main.cpp"))
    in_order(main, ["headset::device_extensions(want, exts);", "leia::device_extensions(want, exts);"],
             "create_device (the Win32 sharing beside the headset's)")
    close = flat(section(read("gpu", "vk", "vk_main.cpp"), "void mkwvk_close_asked(void) {", "\n}\n"))
    in_order(close, ["headset::close();", "leia::close();", "if (dlssg_shutdown()) return;"],
             "mkwvk_close_asked (the weaver let go before Streamline's early return)")


def check_sides():
    leia = read("gpu", "vk", "vk_leia.cpp")
    pic = read("gpu", "vk", "vk_leia_picture.cpp")
    need('#include "vk_work.h"' not in leia, "the Leia thread's command buffers are its own, outside the recorder")
    incs = re.findall(r'^#include "([^"]+)"', pic, re.M)
    need(incs and incs[-1] == "vk_work.h", "the present's copies go through the recorder (vk_work.h last)")
    abi = read("gpu", "leia", "leia_sr_abi.h")
    need('#define LEIA_SR_GET_API "longshot_leia_sr_get_api"' in abi and "#define LEIA_SR_ABI_VERSION 2" in abi,
         "the module's ABI header")
    mod = read("gpu", "leia", "longshot_leia_sr.cpp")
    need("longshot_leia_sr_get_api(uint32_t version)" in mod and "LEIA_SR_ABI_VERSION" in mod, "the module exports the API")
    f = flat(leia)
    need('path += "longshot_leia_sr.dll";' in f and "for (const std::string& dir : {game_folder_path(), exe_module_string()})" in f
         and "LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS" in f,
         "the module looked for beside the game, then the executable")
    need("get(LEIA_SR_ABI_VERSION)" in f, "the module asked for the header's ABI version")
    need('if (dev.hdr) return give_up(' in f, "HDR output refuses the weave (SDR)")
    # (and never comes: the surface stays SDR in this mode, HDR switched on while playing too; gpu/vk/tests/present/hdr_sdr_why.cpp
    # runs the choice)
    swap = flat(read("gpu", "vk", "vk_main.cpp"))
    need("const bool leia_on = leia::wanted();" in swap and "const bool held = headset_on || leia_on;" in swap
         and "== VK_COLOR_SPACE_HDR10_ST2084_EXT && !held &&" in swap and ": leia_on ? hdr_sdr_leia" in swap,
         "create_swapchain keeps the surface SDR for the Leia SR output")
    need('status.hdrSdrWhy == 6", text = "The picture stays SDR: Leia SR shows it in SDR."' in read("game", "mods", "hdr", "mod.toml"),
         "the HDR row says why under Leia SR")
    # (how far ahead the eyes are predicted: the module's, off unless asked for)
    m = flat(mod)
    need("if (const int n = predictFrames()) m->sr->SetLatencyInFrames(static_cast<unsigned long long>(n));" in m
         and "return n < 1 ? 0 : n > 4 ? 4 : n;" in m and 'std::getenv("HOS_LEIA_PREDICT")' in m,
         "HOS_LEIA_PREDICT sets the weaver's prediction, 1 to 4 frames")
    submit = flat(section(leia, "bool submit(uint64_t wait, uint64_t signal) {", "\n}\n"))
    need("const auto queue = headset::queue_hold(); r = vkQueueSubmit2(dev.queue, 1, &si, b.fence);" in submit,
         "the Leia thread submits under the queue's lock")
    one = flat(section(leia, "bool weave_one(int k, uint64_t f) {", "\nvoid run() {"))
    in_order(one, ["barrier(b.cmd, b.pair, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_GENERAL, 1);",
                   "barrier(b.cmd, b.pair, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL, -1);",
                   "if (!submit(b.val, n))",
                   "const bool ok = b.api->weave(b.h, n, n + 1);",
                   "vkWaitSemaphores(dev.device, &wi, 2000000000ull)",
                   "barrier(b.cmd, b.woven, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL, 1);",
                   "barrier(b.cmd, b.woven, VK_IMAGE_LAYOUT_GENERAL, VK_IMAGE_LAYOUT_GENERAL, -1);",
                   "if (!submit(0, 0))",
                   "s.woven_seq[j] = ++s.seq;"],
             "weave_one (the pair given to D3D12, the weave waited for on the CPU, the woven image taken back and published)")
    bar = flat(section(leia, "void barrier(VkCommandBuffer cmd, VkImage img, VkImageLayout from, VkImageLayout to, int pass) {",
                       "\n}\n"))
    need("bb.srcQueueFamilyIndex = pass == 1 ? VK_QUEUE_FAMILY_EXTERNAL : pass == -1 ? dev.queue_family : VK_QUEUE_FAMILY_IGNORED;"
         in bar and
         "bb.dstQueueFamilyIndex = pass == 1 ? dev.queue_family : pass == -1 ? VK_QUEUE_FAMILY_EXTERNAL : VK_QUEUE_FAMILY_IGNORED;"
         in bar, "the shared images handed over between Vulkan's queue and the outside")


def check_builder_and_switches():
    build = flat(read("builder", "crates", "build-driver", "src", "build.rs"))
    need('let leia = p.root.join("gpu/leia"); if windows && leia.join("bin/longshot_leia_sr.dll").is_file() { '
         'files.push((leia.join("bin/longshot_leia_sr.dll"), game_dir.join("longshot_leia_sr.dll")));' in build,
         "the builder puts the module beside the game")
    need('for name in ["LICENSE", "SR-lib-LICENSE.txt", "README.md"] { files.push((leia.join(name), '
         'p.out.join("data/licenses/leia_sr").join(name))); }' in build, "the module's licences in data/licenses/leia_sr")
    sw = read("gpu", "vk", "switches.def")
    for name in ("HOS_LEIA_SIMULATE", "HOS_LEIA_SIMULATE_VIEW", "HOS_LEIA_VIEW", "HOS_LEIA_DEBUG"):
        need("SW(%s," % name in sw, "switches.def: " + name)
    need("interlaced_reversed, tab, frame_packing (" in sw and " or leia (Leia SR" in sw, "RX_VK_STEREO's row names leia")


def check_view_size():
    # Each view is the window's size unless HOS_LEIA_VIEW asks otherwise: the SR SDK's recommended size (1920x1080 on a 4K
    # panel) blurred every window above it, on a real SR display (2026-12-13). sdk brings that size back; WxH stays.
    leia = read("gpu", "vk", "vk_leia.cpp")
    body = section(leia, "void view_size(", "\n}\n")
    in_order(body, ['const char* e = getenv("HOS_LEIA_VIEW");',
                    'if (sscanf(e, "%ux%u", &x, &y) == 2 && x && y) return void((*vw = x, *vh = y, *source = "HOS_LEIA_VIEW"));',
                    'if (!e || _stricmp(e, "sdk") != 0) return void((*vw = W, *vh = H, *source = "the window\'s size"));',
                    'if (b.api->view_size(b.h, &x, &y) && x && y) return void((*vw = x, *vh = y, *source = "recommended by the SR SDK"));',
                    '*vw = std::max(1u, W / 2), *vh = std::max(1u, H / 2)'],
             "view_size: WxH, then the window's size unless sdk, then the SDK's size, then half the window")
    need('"full"' not in body, "view_size: full needs no case of its own (it is the default)")
    sw = read("gpu", "vk", "switches.def")
    need('SW(HOS_LEIA_VIEW, diag, string, "unset: the window\'s size"' in sw, "switches.def: HOS_LEIA_VIEW's default is the window's size")


def check_pacing():
    # The woven picture shown each frame: tagged with the frame it was woven from, so repeats and skips are counted (the
    # stutter a tester saw in Leia SR alone, smooth in 2D and side by side); HOS_LEIA_STEADY defaults to 2 (0 opts out).
    state = read("gpu", "vk", "vk_leia_state.h")
    need("constexpr int kPairs = 4, kWoven = 6, kWovenAsWoven = 4;" in state, "the slots: six woven with steady, four without")
    for field in ("uint64_t frame = 0;", "uint64_t pair_frame[kPairs]{};", "uint64_t woven_frame[kWoven]{};",
                  "uint64_t shown_frame = 0;", "bool posted = false;", "std::atomic<uint32_t> pairs_passed{0}, weaves_left_out{0};",
                  "int steady = kSteadyDefault;"):
        need(field in state, "vk_leia_state.h: " + field)
    leia = read("gpu", "vk", "vk_leia.cpp")
    run = section(leia, "void run() {", "\n}\n")
    in_order(run, ["if (s.steady) {",
                   "s.cv.wait_for(lk, std::chrono::milliseconds(1), [&] { return s.closing || s.posted || waiting(); });",
                   "} else {",
                   "s.cv.wait_for(lk, std::chrono::milliseconds(2), [&] { return s.closing; });",
                   "if (k < 0 || (s.steady ? s.pair_values[i] < s.pair_values[k] : s.pair_values[i] > s.pair_values[k])) k = i;",
                   "if (!s.steady && n > 1) s.pairs_passed.fetch_add",
                   "f = s.pair_frame[k];", "if (!weave_one(k, f)) {"],
             "run: the oldest pair with steady, woken by a pair stored; the newest and 2 ms steps without")
    weave = section(leia, "bool weave_one(int k, uint64_t f) {", "\n}\n")
    in_order(weave, ["const int slots = s.steady ? kWoven : kWovenAsWoven;",
                     "if (s.woven_busy[i] > done) continue;",
                     "if (s.steady ? !s.woven_seq[i] || s.woven_frame[i] < s.shown_frame : i != newest) j = i;",
                     "s.weaves_left_out.fetch_add(1, std::memory_order_relaxed);",
                     "s.woven_frame[j] = f;", "s.woven_seq[j] = ++s.seq;"],
             "weave_one: a woven picture not shown yet kept with steady; its frame published with it")
    pic = read("gpu", "vk", "vk_leia_picture.cpp")
    pres = section(pic, "VkImage present(", "\n}\n")
    in_order(pres, ["fr = ++s.frame;",
                    "k = headset_rules::free_slot(s.pair_values, kPairs, done, s.pair_reading);",
                    "s.pair_values[i] <= s.pair_taken",
                    "if (k < 0) pacing.no_pair++;",
                    "s.pair_frame[k] = fr;", "s.posted = true;",
                    "if (wf && wf == s.shown_frame) pacing.repeats++;",
                    "pacing.skipped += (uint32_t)(wf - s.shown_frame - 1);",
                    "pacing.tick(s);"],
             "present: each pair's frame, the woven one shown counted")
    need("Leia SR pacing (%.1f s, %s): %u frames, %u shown, %u repeated, %u skipped" in flat(pic),
         "the pacing's log line every 10 s")


def check_fix1_pair_reading_release():
    # Fix 1: releasing s.pair_reading on resize size-mismatch early return in weave_one() and on shared_images() failure in run().
    leia = read("gpu", "vk", "vk_leia.cpp")
    weave = flat(section(leia, "bool weave_one(int k, uint64_t f) {", "\n}\n"))
    in_order(weave, ["if (p.w != 2 * b.vw || p.h != b.vh) {",
                     "std::lock_guard lk(s.mu);",
                     "s.pair_reading = -1;",
                     "return true;"],
             "weave_one: release s.pair_reading before early return on older-size pair")
    run = flat(section(leia, "void run() {", "\n}\n"))
    in_order(run, ["if (wnd && !shared_images((uint32_t)(wnd >> 32), (uint32_t)wnd)) {",
                   "std::lock_guard lk(s.mu);",
                   "s.pair_reading = -1;",
                   "return;"],
             "run: release s.pair_reading if shared_images fails")


def check_fix2_show_retire_on_resize():
    # Fix 2: retire s.show instead of destroying an in-flight swapchain blit source on window resize.
    pic = read("gpu", "vk", "vk_leia_picture.cpp")
    reap = flat(section(pic, "void reap_show(", "\n}\n"))
    in_order(reap, ["if (now_frame >= d.frame + 4 && done >= d.value) {",
                    "destroy_image(d.image, d.memory);"],
             "reap_show: destroy retired s.show only once 4 frames and timeline value are past")
    pres = flat(section(pic, "VkImage present(", "\n}\n"))
    in_order(pres, ["reap_show(cur_frame, done);",
                    "if (s.show.image && (s.show.w != o.w || s.show.h != o.h)) {",
                    "show_retired.push_back({s.show.image, s.show.memory, show_value, show_frame});",
                    "s.show = {};",
                    "if (!fit(s.show, o.w, o.h,",
                    "show_value = value, show_frame = cur_frame;"],
             "present: retire old s.show before fit() on resize and record frame/value")


def check_fix3_atomic_view_size():
    # Fix 3: pack view width/height into one uint64_t atomic so present() never reads a torn size across a resize.
    state = read("gpu", "vk", "vk_leia_state.h")
    need("std::atomic<uint64_t> view{0};" in state, "vk_leia_state.h: single packed atomic view")
    need("view_w" not in state and "view_h" not in state, "vk_leia_state.h: no split view_w/view_h atomics")
    leia = read("gpu", "vk", "vk_leia.cpp")
    need("s.view.store((uint64_t)vw << 32 | vh, std::memory_order_release);" in leia,
         "vk_leia.cpp: release-store packed view size")
    pic = read("gpu", "vk", "vk_leia_picture.cpp")
    in_order(pic, ["const uint64_t view = s.view.load(std::memory_order_acquire);",
                   "const uint32_t vw = (uint32_t)(view >> 32), vh = (uint32_t)view;"],
             "vk_leia_picture.cpp: acquire-load packed view size")


def check_fix4_steady_monotonic_no_jump():
    # Fix 4: steady pacing never jumps ahead of target (startup / gaps) and never steps backwards below s.shown_frame.
    pic = read("gpu", "vk", "vk_leia_picture.cpp")
    pres = flat(section(pic, "VkImage present(", "\n}\n"))
    in_order(pres, ["if (s.steady) {",
                    "const uint64_t target = s.frame > (uint64_t)s.steady ? s.frame - (uint64_t)s.steady : 0;",
                    "if (s.woven_seq[i] && s.woven_frame[i] <= target && s.woven_frame[i] >= s.shown_frame &&",
                    "if (j < 0 && s.shown_frame)",
                    "if (s.woven_seq[i] && s.woven_frame[i] == s.shown_frame)",
                    "} else {",
                    "if (s.woven_seq[i] && (j < 0 || s.woven_seq[i] > s.woven_seq[j])) j = i;"],
             "present: steady picks <= target and >= shown_frame, holding shown_frame on gaps; else picks newest")


def check_fix5_steady_cap_and_default():
    # Fix 5: default steady = 2 (opt-out HOS_LEIA_STEADY=0) and cap at kSteadyMax = 2 so kWoven = 6 never overflows.
    state = read("gpu", "vk", "vk_leia_state.h")
    need("constexpr int kSteadyDefault = 2, kSteadyMax = 2;" in state,
         "vk_leia_state.h: kSteadyDefault = 2, kSteadyMax = 2")
    leia = read("gpu", "vk", "vk_leia.cpp")
    start = flat(section(leia, "bool start(uint32_t W, uint32_t H) {", "\n}\n"))
    in_order(start, ["st().steady = kSteadyDefault;",
                     'getenv("HOS_LEIA_STEADY")',
                     "st().steady = n <= 0 ? 0 : n > kSteadyMax ? kSteadyMax : n;",
                     "b.thread = std::thread(run);"],
             "start: steady defaults to kSteadyDefault and clamps HOS_LEIA_STEADY to 0..kSteadyMax")
    sw = read("gpu", "vk", "switches.def")
    need('SW(HOS_LEIA_STEADY, diag, int, "2: steady 2",' in sw,
         "switches.def: HOS_LEIA_STEADY defaults to 2: steady 2")


def main():
    check_mode()
    check_present()
    check_device_and_close()
    check_sides()
    check_builder_and_switches()
    check_view_size()
    check_pacing()
    check_fix1_pair_reading_release()
    check_fix2_show_retire_on_resize()
    check_fix3_atomic_view_size()
    check_fix4_steady_monotonic_no_jump()
    check_fix5_steady_cap_and_default()
    print("PASS: the Leia SR mode packs the full pair, hands it to the module and shows its weave over the whole window")


if __name__ == "__main__":
    main()
