# SPDX-License-Identifier: GPL-3.0-or-later
"""The Sharpness row in both eyes (stereo; gpu/vk/vk_draw.cpp finish_right_eye_picture, gpu/vk/vk_sharpen.cpp sharpen_run).

The row sharpens the gameplay upscale's picture right after the upscale writes it (finish_upscale_picture). In a stereo
frame the right eye's upscale is a stand-in written into the picture's twin, and its dispatch returned before anything ran
over it: the left eye was sharpened, the right was not, so the eyes differed (the 3D monitor shows a sharp eye and a soft
one; play.cmd set the row to 0 for that). Now the right eye's dispatch finds its picture as the left eye's does
(upscale_picture with right_eye; the left eye's request alone otherwise) and finish_right_eye_picture draws the row over its twin
on both of the ways the right eye's upscale is written: a stand-in's early return, and the game's own network.

The source: upscale_picture refuses the right eye unless asked for it; the dispatch asks only in the right eye with the row
on, or with a mods' world layer (tests/test_stereo_world_layer.py); both right-eye paths reach finish_right_eye_picture, which takes the picture under finish_upscale_picture's own condition
(its format pair, level 0, the row on, not MAKO's) in the right eye alone. sharpen_run with right_eye copies from and
stores into the twin (stereo_eyes_image, a storage view of the twin), refuses when the picture has none, reads the twin of
the scene's depth in GENERAL (never the left eye's depth, a disparity away), and leaves texture_written to the left eye.
No game or GPU is needed.

python -I -B tests/test_stereo_sharpen.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRAW = ROOT / "gpu" / "vk" / "vk_draw.cpp"
SHARPEN = ROOT / "gpu" / "vk" / "vk_sharpen.cpp"


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def flat(text):
    return " ".join(text.split())


def in_order(text, steps, what):
    at = -1
    for step in steps:
        i = text.find(step, at + 1)
        if i < 0:
            raise SystemExit("FAIL: %s lacks, in order: %s" % (what, step))
        at = i


def need(cond, what):
    if not cond:
        raise SystemExit("FAIL: " + what)


def check_draw(draw):
    pic = flat(section(draw, "static Texture* upscale_picture(", "\n}\n"))
    need("bool stereo = false, bool right_eye = false) {" in pic, "upscale_picture takes a right_eye request")
    need("if (p.stages.empty() || (stereo_eye_right && !right_eye) ||" in pic,
         "upscale_picture refuses the right eye unless it is asked for it")

    fn = flat(section(draw, "static void finish_right_eye_picture(", "\n}\n"))
    in_order(fn, ["const bool takes = !sharpen_only || (picture && in && temporal_sharpen_pair(in->format, picture->format));",
                  "if (stereo_eye_right && picture && takes && !level && sharpen_on() && !temporal_mako_drew(picture) &&",
                  "sharpen_run(cmd, picture, in, true))", "bound().reset();"],
             "finish_right_eye_picture (finish_upscale_picture's condition, the right eye alone, its twin)")
    fin = flat(section(draw, "static void finish_upscale_picture(", "\n}\n"))
    need("if (picture && takes && !level && sharpen_on() && !temporal_mako_drew(picture) && sharpen_run(cmd, picture, in))" in fin,
         "finish_upscale_picture still sharpens the left eye's picture as before")

    disp = flat(section(draw, "void dispatch(VkCommandBuffer cmd, NvnState& s, uint32_t x", "\n}\n"))
    in_order(disp, ["Texture* const picture = upscale_picture(s, p, &picture_level, &scene_in, &scene_format, &sharpen_only,",
                    "Texture* const right_picture = stereo_eye_right && (sharpen_on() || world_layer_any())",
                    "? upscale_picture(s, p, &right_level, &right_in, nullptr, &right_sharpen_only, nullptr, true, true)",
                    ": nullptr;",
                    "if (stereo_eye_right && (temporal_stand_in(cmd, s, p) || taau_stand_in(cmd, s, p)))",
                    "return finish_right_eye_picture(cmd, right_picture, right_level, right_in, right_sharpen_only), void(st_dispatches++);",
                    "finish_upscale_picture(cmd, picture, picture_level, scene_in, !sharpen_only, !sharpen_only);",
                    "finish_right_eye_picture(cmd, right_picture, right_level, right_in, right_sharpen_only);",
                    "st_dispatches++;"],
             "dispatch (the right eye's picture asked for, sharpened after a stand-in and after the game's network)")
    # (and a third: a network that does not translate, drawn by upscale_stub in each eye since its right eye's run is armed,
    # stub_right_eye_armed: the right eye's picture takes the row alone, the left eye's finish_upscale_picture)
    # (Longshot 4.2: the stand-in's condition named, `stub`, for its memory admission first)
    in_order(disp, ["const bool stub = !cp || cp->failed || slow_network;", "if (stub && upscale_stub(cmd, s, stub_key)) {",
                    "const bool pair = temporal_colour_pair(stub_input->format, stub_picture->format);",
                    "if (stereo_eye_right) finish_right_eye_picture(cmd, stub_picture, 0, stub_input, !pair);",
                    "else finish_upscale_picture(cmd, stub_picture, 0, stub_input, pair, pair);"],
             "dispatch (the stub's picture: the right eye sharpened, the left eye's takers)")
    need(disp.count("finish_right_eye_picture(") == 3, "dispatch sharpens the right eye on exactly its three upscale paths")


def check_sharpen(src):
    depth = flat(section(src, "VkImageView scene_depth(", "\n}\n"))
    # (Longshot 4.2: scene_depth also gives the depth's layout, as the left eye's may be the copy an async DLSS took)
    need("VkImageView scene_depth(VkCommandBuffer cmd, const Texture* in, Push& pc, VkImageLayout& layout, bool right_eye) {" in depth,
         "scene_depth takes the eye")
    in_order(depth, ["if (right_eye) {",
                     "view = stereo_eyes_twin_view(sc.depth, VK_IMAGE_VIEW_TYPE_2D, sc.depth->format, VK_IMAGE_ASPECT_DEPTH_BIT, 0, 1, 0, 1, "
                     "VkComponentMapping{}, VK_IMAGE_USAGE_SAMPLED_BIT);", "layout = VK_IMAGE_LAYOUT_GENERAL;", "} else {",
                     "view = temporal_tail_depth(", "if (!view) view = temporal_scene_depth_view(cmd, sc.depth);"],
             "scene_depth (the right eye its twin of the depth in GENERAL, the left eye the scene's own)")

    run = flat(section(src, "bool sharpen_run(VkCommandBuffer cmd, Texture* picture, const Texture* in, bool right_eye) {",
                       "\nvoid sharpen_poll()"))
    in_order(run, ["const VkImage image = why ? VK_NULL_HANDLE : right_eye ? stereo_eyes_image(picture) : picture->image;",
                   'if (!why && right_eye && image == picture->image) why = "the right eye has no twin of the picture";',
                   "right_eye ? stereo_eyes_twin_view(picture, VK_IMAGE_VIEW_TYPE_2D, picture->format, VK_IMAGE_ASPECT_COLOR_BIT, "
                   "0, 1, 0, 1, VkComponentMapping{}, VK_IMAGE_USAGE_STORAGE_BIT) : picture_view(s, picture);",
                   "vkCmdCopyImage(cmd, image, VK_IMAGE_LAYOUT_GENERAL, s.image, VK_IMAGE_LAYOUT_GENERAL, 1, &copy);",
                   "const VkImageView depth = scene_depth(cmd, in, pc, depth_layout, right_eye);",
                   "depth ? depth_layout : VK_IMAGE_LAYOUT_GENERAL",
                   "if (!right_eye) texture_written(picture);"],
             "sharpen_run (the right eye's twin copied, stored into, its twin depth in GENERAL)")
    need("picture->image, VK_IMAGE_LAYOUT_GENERAL, s.image" not in run, "sharpen_run copies from the eye's own image")
    need('#include "vk_stereo_eyes.h"' in src and src.index('#include "vk_stereo_eyes.h"') < src.index('#include "vk_work.h"'),
         "vk_sharpen.cpp includes the stereo eyes' header before vk_work.h")


def main():
    check_draw(DRAW.read_text(encoding="utf-8"))
    check_sharpen(SHARPEN.read_text(encoding="utf-8"))
    print("PASS: the Sharpness row is drawn over the right eye's twin of the picture, by its own depth, on both upscale paths")


if __name__ == "__main__":
    main()
