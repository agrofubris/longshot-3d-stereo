# SPDX-License-Identifier: GPL-3.0-or-later
"""The mods' world layer and coat in both eyes (stereo): the Christmas event's falling snow, lights and models, and its lying snow.

The world layer (gpu/vk/vk_world_layer.cpp) is drawn over the gameplay upscale's picture with the scene's camera. It was
drawn in the left eye alone, so its flakes and lights were in one eye. Now the right eye's picture has it too, drawn into
the twin with the right eye's camera (vk_stereo_eyes.cpp stereo_eyes_view_projection) against the twin of the scene's depth.

The coat (gpu/vk/vk_coat.cpp) is drawn inside the game's materials, each draw with a set that names its camera's block. The
right eye's draws are mostly recorded again by the fast replay (vk_draw.cpp stereo_plan_replay), which bound the coat's
pipeline and not its set: the right eye read whatever set was left, and most of the ground had no snow in it.

The maths is checked by gpu/vk/tests/world/world_layer.cpp and gpu/vk/tests/coat/coat_view.cpp; this is the wiring, from the
sources. No game or GPU is needed.

python -I -B tests/test_stereo_world_layer.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / "gpu" / "vk" / name).read_text(encoding="utf-8")


def part(text, start, end="\n}\n"):
    if text.count(start) != 1:
        raise SystemExit("FAIL: expected exactly one: " + start)
    i = text.index(start)
    return " ".join(text[i:text.index(end, i)].split())


def in_order(text, steps, what):
    at = -1
    for step in steps:
        i = text.find(step, at + 1)
        if i < 0:
            raise SystemExit("FAIL: %s lacks, in order: %s" % (what, step))
        at = i


def check_layer():
    draw = read("vk_draw.cpp")
    in_order(part(draw, "static void finish_right_eye_picture("),
             ["if (stereo_eye_right && picture && takes && !level && world_layer_any() && world_layer_run(cmd, picture, true)) bound().reset();",
              "sharpen_run(cmd, picture, in, true)"], "finish_right_eye_picture (the layer, then the Sharpness row over it)")
    in_order(part(draw, "static void finish_upscale_picture("), ["world_layer_run(cmd, picture)", "sharpen_run(cmd, picture, in)"],
             "finish_upscale_picture (the same order in the left eye)")
    if "stereo_eye_right && (sharpen_on() || world_layer_any())" not in draw:
        raise SystemExit("FAIL: the right eye's picture is not looked for when only the world layer needs it")

    run = part(read("vk_world_layer.cpp"), "bool world_layer_run(VkCommandBuffer cmd, Texture* picture, bool right_eye) {")
    in_order(run, ["if (right_eye && !stereo_eyes_view_projection(sc.view_projection, sc.projection))",
                   "if (right_eye && stereo_eyes_image(picture) == picture->image)",
                   "right_eye ? stereo_eyes_twin_view(picture,", ": view_of(s, picture->image,",
                   "right_eye ? stereo_eyes_twin_view(depth,", ": view_of(s, depth->image,",
                   "if (right_eye && (!target || !depth_view)) return"],
             "world_layer_run (the right eye's camera, picture and depth, or not drawn in it)")
    if run.count("texture_written(picture);") != run.count("if (!right_eye) texture_written(picture);"):
        raise SystemExit("FAIL: the right eye's pass notes the left eye's picture written")

    cam = part(read("vk_stereo_eyes.cpp"), "bool stereo_eyes_view_projection(float vp[16], const float p[16]) {")
    in_order(cam, ["if (!stereo_eye_right) return false;", "const float k = eye_k();",
                   "stereo_view_projection_patch(vp, p, stereo_eyes_wide(), k, effective_conv(k, pic_p00), camera_in_projection())"],
             "stereo_eyes_view_projection (the separation and focus the right eye's own draws have)")


def check_coat():
    coat = read("vk_coat.cpp")
    slot = part(coat, "uint32_t slot_of(uint64_t at,")
    in_order(slot, ["c.right == stereo_eye_right) return slot;", "if (stereo_eye_right) stereo_eyes_camera(", "coat_view::block_of(c,",
                    "height, stereo_eye_right}, k.source[slot] = source;"], "slot_of (a block an eye, the right one's moved)")
    in_order(part(coat, "void bind_right("), ["if (left < kSlots) {", "st().source[left];", "slot = slot_of(", "bind_block("],
             "bind_right (made of what the left eye's block was made of)")

    draw = read("vk_draw.cpp")
    in_order(part(draw, "void stereo_plan_after_draw("), ["rec.coat_set = p.coat_set;", "if (p.coat_set) rec.coat_at = coat::bound_at();"],
             "stereo_plan_after_draw (the coat kept with the draw)")
    replay = part(draw, "void stereo_plan_replay(")
    in_order(replay, ["run_fallback(", "coat_layout = VK_NULL_HANDLE;", "vkCmdBindPipeline(", "// 3. Descriptors", "cb.coat_prog = nullptr;",
                      "if (coat_layout != rec.layout || coat_cmd != cmd) coat_layout = VK_NULL_HANDLE;", "if (rec.coat_set) {",
                      "coat::bind_right(cmd, rec.layout, rec.coat_set, rec.coat_at, coat_layout != VK_NULL_HANDLE);", "// 4. Push constants"],
             "stereo_plan_replay (the coat's set bound after the draw's own, before it is drawn)")


def main():
    check_layer()
    check_coat()
    print("PASS: the mods' world layer and coat are drawn in the right eye, with its own camera")


if __name__ == "__main__":
    main()
