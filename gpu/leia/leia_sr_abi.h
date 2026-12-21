// SPDX-License-Identifier: MIT
// Copyright (c) 2026 agrofubris. MIT, not GPL: the module links Leia's SR SDK (MIT, its runtime proprietary); the license
// texts are LICENSE (this module's) and SR-lib-LICENSE.txt (SR-lib's and the SR SDK's) beside this file.
//
// Leia SR (Simulated Reality): the C interface between the game's renderer (longshot_vk.dll, Vulkan) and
// longshot_leia_sr.dll, the optional module that links Leia's SR SDK (longshot_leia_sr.cpp, built apart with MSVC against
// SR-lib: build_leia_sr.py). Ported from SpaceAnimalsRecomp 3D's sar_leia_sr.dll (the same author, the same ABI).
//
// The game renders in Vulkan; the SDK weaves only in Direct3D 9 to 12 or OpenGL. So the module does all the Direct3D 12: a
// device on the card Vulkan uses (the same LUID), its queue, the pair and the woven image shared (B8G8R8A8_UNORM, NT handles
// Vulkan imports), a shared fence that Vulkan imports as a timeline semaphore, and the weave itself, called as in the ports
// checked on SR displays: sRGB conversion off on both sides, viewport and scissor set on the command list right before
// Weave(), the input's size and format read again every frame. The renderer thus has no SR import and no Direct3D header:
// without the module, or without the SR Platform it delay-loads, the Leia SR output shows the pair side by side.
//
// The module exports one function, longshot_leia_sr_get_api(version), which gives this structure for the version it
// implements and nullptr otherwise. Both sides must have the same layout: change the version with every change.
#pragma once
#include <cstdint>

// 2 (2026-11-19, SpaceAnimalsRecomp 3D): view_size, and resize sets a view's size apart from the woven image's
#define LEIA_SR_ABI_VERSION 2
#define LEIA_SR_GET_API "longshot_leia_sr_get_api"

struct leia_sr_api_v2 {
    uint32_t version;   // LEIA_SR_ABI_VERSION
    uint32_t pad;

    // luid: the 8 bytes of VkPhysicalDeviceIDProperties::deviceLUID (Vulkan's card); window: the presented HWND (the weaver
    // reads its position on the display). Makes the D3D12 device, its queue, the weaver and the shared fence (*out_fence: an
    // NT handle, closed by the caller once imported). false: no SR runtime, service or SR display (or no D3D12 on this card);
    // the caller does not try again.
    bool (*create)(const uint8_t* luid, void* window, void** out_handle, void** out_fence);

    // A view's size as the SDK recommends it (SR::Display::getRecommendedViewsTextureWidth/Height, read as in the SDK's
    // directx12_weaving example): the weaver takes a pair of 2 x w x h. By default the SDK gives half the display's physical
    // resolution each way (1920 x 1080 on a 4K SR display). false: unknown.
    bool (*view_size)(void* handle, uint32_t* w, uint32_t* h);

    // (Re)makes the pair (2 x view_w x view_h, the left eye on the left) and the woven image (width x height: the window),
    // B8G8R8A8_UNORM, shared: *out_pair and *out_woven, NT handles (D3D12 resources) closed by the caller once imported. To be
    // called with the GPU idle (no Vulkan or D3D12 work in flight on the old ones).
    bool (*resize)(void* handle, uint32_t view_w, uint32_t view_h, uint32_t width, uint32_t height, void** out_pair,
                   void** out_woven);

    // On the GPU, on the D3D12 queue: wait for the fence to reach wait_value (the pair written by Vulkan), weave the pair into
    // the woven image, then signal signal_value. The signal is set even when the weave fails, so Vulkan never waits in vain.
    // false: this weave failed (the caller gives up the Leia output).
    bool (*weave)(void* handle, uint64_t wait_value, uint64_t signal_value);

    // Waits for the module's work, then lets go of the weaver, the SR context and the D3D12 objects.
    void (*destroy)(void* handle);

    // Each line of the module ("[LeiaSR] ...") goes through log (the game's log); nullptr: stderr. Set before create.
    void (*set_log)(void (*log)(const char* line));
};

typedef const void* (*leia_sr_get_api_fn)(uint32_t version);
