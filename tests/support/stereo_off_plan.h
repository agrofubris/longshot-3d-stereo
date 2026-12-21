// (stereo port) vk_draw.cpp's stereo replay plan (RX_VK_STEREO_REPLAY_PLAN, stereo_replay_plan.h) and its draw-pair count,
// as the descriptor builds see them with stereo off: nothing captured, no camera uniform patched. With stereo_off.h, for a
// check whose cut carries the plan's notes in the descriptor and bank paths (stereo_off.h has the eye's own).
#pragma once

#include <cstdint>
#include <vector>

#include "gpu/vk/stereo_replay_plan.h"

inline thread_local bool plan_capturing = false;
struct PlanLastUboOff {   // (vk_draw.cpp PlanLastUbo: the uniform buffer a captured draw read last)
    bool is_cam = false, is_c1 = false;
    const void* c1_stage = nullptr;
    uint64_t ubo_addr = 0, ubo_n = 0;
    const uint8_t* bank_bytes = nullptr;
    uint32_t bank_n = 0;
    mkwvk::stereo_replay_plan::CamUboPatch cam{};
};
inline thread_local PlanLastUboOff plan_last_ubo{};
inline std::vector<mkwvk::stereo_replay_plan::TwinImgPatch>& plan_dw_twins() {   // (vk_draw.cpp: a TLS_OBJECT)
    thread_local std::vector<mkwvk::stereo_replay_plan::TwinImgPatch> v;
    return v;
}
template <class... A> inline void plan_note_ubo_after_uniform_range(A&&...) {}
inline bool stereo_pair_count_on() { return false; }   // (HOS_STEREO_PAIR_COUNT unset)
inline thread_local bool pair_last_ubo_cam = false;
