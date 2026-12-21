// (stereo port) The stereo calls that the renderer's cuts now carry, as they answer with stereo off: no Stereo 3D row, no
// HOS_STEREO_EYE harness, no probe, and the left eye (the only one) recording. A check that includes it, ahead of its cuts,
// tests Longshot's own behaviour through our lines as the check was written for; the stereo behaviour itself has its own
// checks (tests/test_stereo_*.py, run by tests/run_all.py). Templates where the real call takes the renderer's Texture,
// which each check declares for itself. A check whose cut defines one of these itself gives the rest on its own.
#pragma once

#include <cstddef>
#include <cstdint>

inline thread_local bool stereo_eye_right = false;   // (vk_stereo_eyes.h: the right eye's copy is never being recorded)
inline int stereo_eyes_row() { return 0; }            // (the Stereo 3D row: off)
inline int stereo_eyes_mode() { return 0; }           // (RX_VK_STEREO: off)
inline bool stereo_eyes_frame() { return false; }     // (no frame runs the right eye)
inline bool stereo_harness_on() { return false; }     // (vk_temporal.cpp: no HOS_STEREO_EYE, no simultaneous stereo)
inline bool stereo_probe_on() { return false; }       // (vk_stereo_probe.h: HOS_STEREO_PROBE unset)
template <class... A> inline void stereo_probe_note_spirv(A&&...) {}
template <class... A> inline void stereo_noise_stage(A&&...) {}   // (vk_progcache.cpp: no HOS_STEREO_SCREEN_NOISE patch)
template <class T> inline bool stereo_eyes_is_eye(const T*) { return false; }
template <class T> inline auto stereo_eyes_image(const T* t) { return t->image; }   // (the left eye writes the texture's own)
template <class T> inline void stereo_eyes_texture_gone(const T*) {}
template <class T> inline void stereo_skin_probe_written(const T*, const char*) {}
template <class T> inline void stereo_eyes_uncovered(const char*, const T*) {}
template <class... A> inline void temporal_route_drew(A&&...) {}   // (vk_temporal.h: the stereo route diagnostic, off)
inline bool stereo_right_cond_take() { return true; }   // (vk_replay.cpp: asked only in the right eye, never here)
// (vk_draw.cpp's own stereo state: no leaf trace op open, no right-eye pass to audit, no right eye's run armed)
inline thread_local bool leaf_op_open = false, leaf_scene_op = false, leaf_op_issued = false;
template <class T> inline bool leaf_scene_target(const T&) { return false; }
namespace replay_audit {
template <class... A> inline void note_pass(A&&...) {}
template <class... A> inline void note_cam(A&&...) {}
}  // namespace replay_audit
template <class... A> inline void stub_right_eye_armed(A&&...) {}
// (vk_xfer.cpp: no replay check or trace (RX_VK_STEREO_REPLAY_CHECK), no right eye's copy or blit)
inline bool stereo_replay_tracing() { return false; }
inline bool stereo_replay_check_on() { return false; }
template <class... A> inline void stereo_replay_trace_copy(A&&...) {}
template <class... A> inline void stereo_replay_check_copy(A&&...) {}
template <class... A> inline void stereo_eyes_copy(A&&...) {}
template <class... A> inline void stereo_eyes_blit(A&&...) {}
