// (stereo) The Leia SR output (Stereo 3D's "Leia SR (eye tracking)", mode 7): the two eyes woven for an eye-tracked,
// glasses-free Leia SR display (Acer SpatialLabs, Samsung Odyssey 3D, Lenovo ThinkPad 3D...) by longshot_leia_sr.dll, the
// MIT module beside the game that links Leia's SR SDK (gpu/leia/: its source, ABI and MSVC build). The renderer has
// no SR import and no Direct3D header: the module does all the Direct3D 12, and the two share the pair, the woven image and a
// fence through Win32 NT handles (VK_KHR_external_memory_win32, VK_KHR_external_semaphore_win32).
//
// As the headset (vk_headset_picture.h), the work is split between the thread that presents and a thread of the Leia output's
// own, neither waiting for the other:
// - the thread that presents (vk_leia_picture.cpp, through vk_work.h's recorder with the frame's other commands): the eyes,
//   packed as a full pair (stereo_eyes_pack, as sbs_full), scaled into a pair slot at a view's size (the window's, or
//   with HOS_LEIA_VIEW=sdk the one the SR SDK recommends: vk_leia.cpp view_size; each eye's picture placed in its view
//   as the window would show it), tagged with the frame's timeline value; and the newest woven picture copied into the
//   picture the window shows (leia_present's answer), over the whole window;
// - the Leia thread (vk_leia.cpp, command buffers of its own under the queue's lock, headset::queue_hold): the newest pair the
//   GPU has done copied into the shared pair, the shared fence signalled; the module's weave (D3D12 waits for it, weaves into
//   the shared woven image, signals the next value); once done, the woven image copied into a woven slot for the present.
// The present shows the woven picture 2 frames back by default (HOS_LEIA_STEADY=2, 1 or 2, or 0 for the newest woven picture);
// its log line 'Leia SR pacing' counts every 10 s the woven pictures shown twice and the frames never shown (vk_leia_picture.cpp
// Pacing). Steady 2 adds about 0.5-1 frame over as-woven's 1.0-1.55 frame lag and removes repeats and skips. The weaver takes
// the eyes' position as it weaves (SR-lib's late latching), predicted 1 frame ahead by SR-lib's default; the woven picture then
// waits for its frame, and V-Sync adds to it, so the eyes are likely 2 or 3 frames on when it is seen. HOS_LEIA_PREDICT=1..4
// (the module's) sets how far ahead, to be compared on an SR display: none here.
//
// Without the module, the SR Platform, an SR display or the drivers' Win32 sharing: the pair is shown side by side as it is (the
// game logs why). The weave is SDR, so in this mode the window's surface stays SDR with the menu's HDR on, switched on while
// playing too (create_swapchain, as with the headset): the woven picture was shown unconverted on an HDR10 surface. The weaver is let go at the game's close (the display back in 2D).
#pragma once

#include <cstdint>
#include <vector>

#include "vk_internal.h"

namespace mkwvk::leia {

/// The Stereo 3D row (or RX_VK_STEREO=leia) asks for the Leia SR output (stereo_eyes_mode() 7)
bool wanted();
/// (vk_main.cpp create_device) The Win32 sharing extensions, when wanted and the driver has them
void device_extensions(std::vector<const char*>& want, const std::vector<VkExtensionProperties>& all);
/// The thread that presents, in the frame's recording (cmd), which signals the replay's timeline at value: the packed pair
/// (pw x ph, both eyes side by side, in GENERAL) handed to the Leia thread, and the newest woven picture copied into the picture
/// the window shows. That picture (in GENERAL, B8G8R8A8_UNORM, *w x *h: the window), or VK_NULL_HANDLE: show the pair itself
/// (no weaver, or no weave done yet)
VkImage present(VkCommandBuffer cmd, VkImage pair, uint32_t pw, uint32_t ph, uint64_t value, uint32_t* w, uint32_t* h);
/// Whether src is the woven picture: the window's present shows it over the whole window, pixel for pixel (the weave is made
/// for the panel's pixels under the window), not fitted to the game's aspect
bool fills_window(VkImage src);
/// The game's close: the Leia thread stopped, the weaver let go (the SR display back in 2D)
void close();

}  // namespace mkwvk::leia
