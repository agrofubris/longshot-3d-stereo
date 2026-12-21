// (stereo) The stereo probe, for milestone 2 of the stereo plan: which programs read which uniform buffer words in every
// stage, and what the bound blocks hold, over a few frames at a time (vk_stereo_probe.cpp). Off unless
// RX_VK_STEREO_PROBE_DIR is set.
#pragma once

#include <cstddef>
#include <cstdint>

namespace Shader {
struct Info;
}

namespace mkwvk {

struct NvnState;
struct Program;

/// RX_VK_STEREO_PROBE_DIR is set: the probe notes every program's reads and captures when asked
bool stereo_probe_on();
/// A stage's SPIR-V as it is translated or read from the program cache (vk_progcache.cpp): its uniform reads and its writes,
/// one line in programs.txt per program key and stage
void stereo_probe_note_spirv(uint64_t key, size_t stage, int nvn_stage, const uint32_t* spirv, size_t words,
                             const Shader::Info& info);
/// A draw (kind "draw" or "mesh") or a dispatch ("dispatch", "indirect") about to be recorded: in a capture, its line in
/// work.txt and each new block it binds dumped
void stereo_probe_work(const NvnState& s, const Program& p, const char* kind, uint32_t width, uint32_t height);

}  // namespace mkwvk
