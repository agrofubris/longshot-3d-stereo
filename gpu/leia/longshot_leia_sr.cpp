// SPDX-License-Identifier: MIT
// Copyright (c) 2026 agrofubris. MIT, not GPL: the module links Leia's SR SDK; the license texts are LICENSE and
// SR-lib-LICENSE.txt beside this file.
//
// longshot_leia_sr.dll: the Longshot stereo port's Leia SR (Simulated Reality) output, for eye-tracked glasses-free displays
// (Acer SpatialLabs, Samsung Odyssey 3D, Lenovo ThinkPad 3D...). Built with MSVC (build_leia_sr.py) against Leia's SR SDK
// through SR-lib (bo3b's wrapper, MIT), which probes the SR runtime before touching it and turns the SDK's exceptions into
// HRESULTs. The SR DLLs are delay-loaded by this module alone: the renderer has no SR import, and a PC without the SR Platform
// gets a create() that fails, then the pair side by side. Ported from SpaceAnimalsRecomp 3D's sar_leia_sr.cpp (same author).
//
// Interface: leia_sr_abi.h (version 2). The game renders in Vulkan; this module does all the Direct3D 12 (a device on the same
// card, a queue, the shared resources and fence, the weave), and the game imports the NT handles.
//
// The weave follows the call checked on SR displays in the author's other ports (vf2_leia_sr.dll, 2026-10-05;
// conker_leia_sr.dll): the weaver made before the context is initialized (SR-lib does both), the input's size and format read
// on the resource every frame, the output format set only when it changes, viewport and scissor set on the command list
// itself (the weaver's viewport does not drive the rasterizer), sRGB conversion off (UNORM on both sides: the pair is already
// gamma encoded), late latching (SR-lib's default), and the eyes predicted one frame ahead (SR-lib's default) or by
// HOS_LEIA_PREDICT's frames.
//
// Diagnostics: HOS_LEIA_SIMULATE=1 makes create() succeed with no SR runtime and replaces the weave by a known copy (the left
// half of the left eye beside the right half of the right eye): the whole Vulkan -> D3D12 -> Vulkan route is checked to the
// pixel with no SR display. Built without SR-lib (LEIA_WITH_SR undefined), the module can only simulate.

#include "leia_sr_abi.h"

#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>

#ifdef LEIA_WITH_SR
#include "SR.hpp"
#include "sr/management/srcontext.h"
#include "sr/world/display/display.h"
#endif

namespace {
using Microsoft::WRL::ComPtr;

void (*g_log)(const char*) = nullptr;   // the game's log (set_log), else stderr

// A switch on: set, and neither empty nor 0 (as the game's env_on reads it)
bool on(const char* name) {
    const char* v = std::getenv(name);
    return v && *v && std::strcmp(v, "0") != 0;
}
// HOS_LEIA_PREDICT: how many frames ahead the eyes' place is predicted, 1 to 4; 0: not set (SR-lib's own, 1), or not a number
int predictFrames() {
    const char* v = std::getenv("HOS_LEIA_PREDICT");
    const int n = v ? std::atoi(v) : 0;
    return n < 1 ? 0 : n > 4 ? 4 : n;
}
void say(const char* fmt, ...) {
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    std::vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    if (g_log) g_log(line);
    else std::fprintf(stderr, "%s\n", line);
}

// An allocator is reset only once its list has run: a ring of lists, each slot kept by the fence value of its last submit.
constexpr int kRing = 3;
constexpr DXGI_FORMAT kFormat = DXGI_FORMAT_B8G8R8A8_UNORM;

struct Leia {
#ifdef LEIA_WITH_SR
    SimulatedReality::SRInterfaceDX12* sr = nullptr;
#endif
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocators[kRing];
    ComPtr<ID3D12GraphicsCommandList> lists[kRing];
    ComPtr<ID3D12Fence> fence;   // shared with Vulkan (a timeline semaphore there)
    HANDLE event = nullptr;
    UINT64 slotValue[kRing] = {};
    UINT64 lastSignal = 0;
    unsigned ring = 0;
    ComPtr<ID3D12DescriptorHeap> rtvHeap;
    ComPtr<ID3D12Resource> pair, woven;
    uint32_t width = 0, height = 0;           // the woven image (the window)
    uint32_t viewW = 0, viewH = 0;            // one view of the pair (2 x viewW x viewH)
    uint32_t recommendW = 0, recommendH = 0;  // the view size the SDK recommends (0: unknown)
    bool outputFormatSet = false, loggedFirstWeave = false, simulate = false;

    bool waitFor(UINT64 value) {
        if (value == 0 || fence->GetCompletedValue() >= value) return true;
        ResetEvent(event);
        if (FAILED(fence->SetEventOnCompletion(value, event))) return false;
        return WaitForSingleObject(event, 2000) == WAIT_OBJECT_0;
    }

    ~Leia() {
        // Lists may still be in flight: waited for before anything is let go. The SDK may throw on a lost device; nothing
        // leaves the C interface.
        if (fence && event) waitFor(lastSignal);
        if (event) CloseHandle(event);
        pair.Reset(), woven.Reset();
        for (int i = 0; i < kRing; i++) lists[i].Reset(), allocators[i].Reset();
#ifdef LEIA_WITH_SR
        try {
            if (sr) sr->Delete();   // the weaver, then the context, in that order
        } catch (...) {
        }
        sr = nullptr;
#endif
        rtvHeap.Reset(), fence.Reset(), queue.Reset(), device.Reset();
    }
};

void transition(ID3D12GraphicsCommandList* l, ID3D12Resource* r, D3D12_RESOURCE_STATES before, D3D12_RESOURCE_STATES after) {
    D3D12_RESOURCE_BARRIER b = {};
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource = r;
    b.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore = before;
    b.Transition.StateAfter = after;
    l->ResourceBarrier(1, &b);
}

bool makeObjects(Leia& m) {
    D3D12_COMMAND_QUEUE_DESC qd = {};
    qd.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    if (FAILED(m.device->CreateCommandQueue(&qd, IID_PPV_ARGS(m.queue.GetAddressOf())))) return false;
    for (int i = 0; i < kRing; i++) {
        if (FAILED(m.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(m.allocators[i].GetAddressOf()))))
            return false;
        if (FAILED(m.device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, m.allocators[i].Get(), nullptr,
                                               IID_PPV_ARGS(m.lists[i].GetAddressOf()))))
            return false;
        m.lists[i]->Close();   // open when made; reset at its first turn
    }
    if (FAILED(m.device->CreateFence(0, D3D12_FENCE_FLAG_SHARED, IID_PPV_ARGS(m.fence.GetAddressOf())))) return false;
    const D3D12_DESCRIPTOR_HEAP_DESC hd = {D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    if (FAILED(m.device->CreateDescriptorHeap(&hd, IID_PPV_ARGS(m.rtvHeap.GetAddressOf())))) return false;
    m.event = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    return m.event != nullptr;
}

// A shared texture: the default heap, D3D12_HEAP_FLAG_SHARED, COMMON between two weaves (Vulkan writes or reads it in
// between); render target allowed (the weaver's output, and the transfer use on the Vulkan side).
bool makeShared(Leia& m, uint32_t w, uint32_t h, ComPtr<ID3D12Resource>& r, HANDLE* handle) {
    D3D12_HEAP_PROPERTIES hp = {};
    hp.Type = D3D12_HEAP_TYPE_DEFAULT;
    D3D12_RESOURCE_DESC d = {};
    d.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    d.Width = w, d.Height = h, d.DepthOrArraySize = 1, d.MipLevels = 1;
    d.Format = kFormat;
    d.SampleDesc.Count = 1;
    d.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
    d.Flags = D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
    if (FAILED(m.device->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_SHARED, &d, D3D12_RESOURCE_STATE_COMMON, nullptr,
                                                 IID_PPV_ARGS(r.ReleaseAndGetAddressOf()))))
        return false;
    return SUCCEEDED(m.device->CreateSharedHandle(r.Get(), nullptr, GENERIC_ALL, nullptr, handle));
}

// The simulated weave (HOS_LEIA_SIMULATE), unscaled: the output cleared to black, then from its top left corner the left half
// of the left eye beside the right half of the right eye (views of vw x vh, cut to the output w x h if they pass it).
void simulatedWeave(Leia& m, ID3D12GraphicsCommandList* l, uint32_t vw, uint32_t vh, uint32_t w, uint32_t h) {
    ID3D12Resource* pair = m.pair.Get();
    ID3D12Resource* out = m.woven.Get();
    transition(l, out, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_RENDER_TARGET);
    const D3D12_CPU_DESCRIPTOR_HANDLE rtv = m.rtvHeap->GetCPUDescriptorHandleForHeapStart();
    m.device->CreateRenderTargetView(out, nullptr, rtv);
    const float black[4] = {0.0f, 0.0f, 0.0f, 1.0f};
    l->ClearRenderTargetView(rtv, black, 0, nullptr);
    transition(l, out, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_DEST);
    transition(l, pair, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_COPY_SOURCE);
    D3D12_TEXTURE_COPY_LOCATION src = {}, dst = {};
    src.pResource = pair, src.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    dst.pResource = out, dst.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    const UINT cw = vw < w ? vw : w, ch = vh < h ? vh : h, half = cw / 2;
    const D3D12_BOX left = {0, 0, 0, half, ch, 1};
    l->CopyTextureRegion(&dst, 0, 0, 0, &src, &left);
    const D3D12_BOX right = {vw + half, 0, 0, vw + cw, ch, 1};
    l->CopyTextureRegion(&dst, half, 0, 0, &src, &right);
    transition(l, out, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_COMMON);
    transition(l, pair, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_COMMON);
}

// HOS_LEIA_SIMULATE_VIEW=WxH (tests): the view size the simulated SDK recommends; unset: unknown (the game then takes its
// fallback, half the window).
void simulatedRecommend(Leia& m) {
    unsigned w = 0, h = 0;
    if (const char* e = std::getenv("HOS_LEIA_SIMULATE_VIEW"); e && std::sscanf(e, "%ux%u", &w, &h) == 2 && w && h)
        m.recommendW = w, m.recommendH = h;
}

#ifdef LEIA_WITH_SR
// The view size the SDK recommends, read as in its directx12_weaving example (SR::Display on a context). SR-lib keeps its
// context to itself: a context of its own for the reading, made once the weaver is (the SR DLLs are loaded then: no
// delay-load exception possible here).
void readRecommend(Leia& m) {
    SR::SRContext* ctx = nullptr;
    try {
        ctx = SR::SRContext::create();
        if (SR::Display* d = ctx ? SR::Display::create(*ctx) : nullptr) {
            const int w = d->getRecommendedViewsTextureWidth(), h = d->getRecommendedViewsTextureHeight();
            say("[LeiaSR] display: %dx%d (physical %dx%d), recommended view %dx%d.", d->getResolutionWidth(),
                d->getResolutionHeight(), d->getPhysicalResolutionWidth(), d->getPhysicalResolutionHeight(), w, h);
            if (w > 0 && h > 0) m.recommendW = uint32_t(w), m.recommendH = uint32_t(h);
        }
    } catch (...) {
        say("[LeiaSR] the SR runtime threw while reading the recommended view size.");
    }
    if (ctx) {
        try {
            SR::SRContext::deleteSRContext(ctx);
        } catch (...) {
        }
    }
}
#endif
}   // namespace

extern "C" {
static bool __cdecl leiaCreate(const uint8_t* luid, void* window, void** outHandle, void** outFence) {
    if (!outHandle || !outFence) return false;
    *outHandle = nullptr, *outFence = nullptr;
    if (!luid || !window) return false;
    try {
        auto m = std::make_unique<Leia>();
        m->simulate = on("HOS_LEIA_SIMULATE");
#ifndef LEIA_WITH_SR
        if (!m->simulate) {
            say("[LeiaSR] module built without the SR SDK: only HOS_LEIA_SIMULATE works.");
            return false;
        }
#endif
        ComPtr<IDXGIFactory4> factory;
        if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(factory.GetAddressOf())))) return false;
        LUID l;
        std::memcpy(&l, luid, sizeof l);
        ComPtr<IDXGIAdapter1> adapter;
        if (FAILED(factory->EnumAdapterByLuid(l, IID_PPV_ARGS(adapter.GetAddressOf())))) {
            say("[LeiaSR] the Vulkan graphics card has no DXGI adapter (LUID not found).");
            return false;
        }
        if (on("HOS_LEIA_DEBUG")) {   // the D3D12 debug layer (Windows' Graphics Tools installed)
            ComPtr<ID3D12Debug> dbg;
            if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(dbg.GetAddressOf())))) dbg->EnableDebugLayer();
        }
        if (FAILED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(m->device.GetAddressOf())))) {
            say("[LeiaSR] no Direct3D 12 device on this graphics card.");
            return false;
        }
        if (!makeObjects(*m)) {
            say("[LeiaSR] couldn't create the weave's Direct3D 12 objects.");
            return false;
        }
        if (m->simulate) {
            say("[LeiaSR] HOS_LEIA_SIMULATE: no SR runtime used, the weave is a known copy.");
            simulatedRecommend(*m);
        } else {
#ifdef LEIA_WITH_SR
            // E_NOINTERFACE (or another failure) with no SR Platform, no service or no SR display: the usual case
            const HRESULT hr = SimulatedReality::CreateSRInterfaceDX12(m->device.Get(), static_cast<HWND>(window), &m->sr);
            if (FAILED(hr) || !m->sr) {
                say("[LeiaSR] no SR runtime, service or display here (CreateSRInterfaceDX12 hr 0x%08lX).",
                    static_cast<unsigned long>(hr));
                m->sr = nullptr;
                return false;
            }
            m->sr->SetShaderSRGBConversion(false, false);
            if (const int n = predictFrames()) m->sr->SetLatencyInFrames(static_cast<unsigned long long>(n));
            readRecommend(*m);
#endif
        }
        HANDLE f = nullptr;
        if (FAILED(m->device->CreateSharedHandle(m->fence.Get(), nullptr, GENERIC_ALL, nullptr, &f))) return false;
        say("[LeiaSR] weaver initialized; the eyes predicted %d frame(s) ahead (%s).", predictFrames() ? predictFrames() : 1,
            predictFrames() ? "HOS_LEIA_PREDICT" : "SR-lib's default");
        *outFence = f;
        *outHandle = m.release();
        return true;
    } catch (...) {
        say("[LeiaSR] the SR runtime threw while initializing.");
        return false;
    }
}

static bool __cdecl leiaViewSize(void* handle, uint32_t* w, uint32_t* h) {
    const Leia* m = static_cast<const Leia*>(handle);
    if (!m || !w || !h || !m->recommendW || !m->recommendH) return false;
    *w = m->recommendW, *h = m->recommendH;
    return true;
}

static bool __cdecl leiaResize(void* handle, uint32_t viewW, uint32_t viewH, uint32_t width, uint32_t height, void** outPair,
                               void** outWoven) {
    Leia* m = static_cast<Leia*>(handle);
    if (!m || !outPair || !outWoven || !viewW || !viewH || !width || !height) return false;
    *outPair = *outWoven = nullptr;
    try {
        m->waitFor(m->lastSignal);
        HANDLE p = nullptr, t = nullptr;
        if (!makeShared(*m, 2 * viewW, viewH, m->pair, &p)) return false;
        if (!makeShared(*m, width, height, m->woven, &t)) {
            CloseHandle(p);
            return false;
        }
        m->viewW = viewW, m->viewH = viewH, m->width = width, m->height = height, m->loggedFirstWeave = false;
        *outPair = p, *outWoven = t;
        return true;
    } catch (...) {
        return false;
    }
}

static bool __cdecl leiaWeave(void* handle, uint64_t waitValue, uint64_t signalValue) {
    Leia* m = static_cast<Leia*>(handle);
    if (!m || !m->queue) return false;
    bool ok = false;
    try {
        // GPU: the pair is written by Vulkan up to waitValue
        if (SUCCEEDED(m->queue->Wait(m->fence.Get(), waitValue)) && m->pair && m->woven) {
            const unsigned slot = m->ring++ % kRing;
            ID3D12CommandAllocator* a = m->allocators[slot].Get();
            ID3D12GraphicsCommandList* l = m->lists[slot].Get();
            if (m->waitFor(m->slotValue[slot]) && SUCCEEDED(a->Reset()) && SUCCEEDED(l->Reset(a, nullptr))) {
                const uint32_t w = m->width, h = m->height;
                if (m->simulate) {
                    simulatedWeave(*m, l, m->viewW, m->viewH, w, h);
                } else {
#ifdef LEIA_WITH_SR
                    transition(l, m->pair.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
                    transition(l, m->woven.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_RENDER_TARGET);
                    const D3D12_CPU_DESCRIPTOR_HANDLE rtv = m->rtvHeap->GetCPUDescriptorHandleForHeapStart();
                    m->device->CreateRenderTargetView(m->woven.Get(), nullptr, rtv);
                    const D3D12_VIEWPORT vp = {0.0f, 0.0f, float(w), float(h), 0.0f, 1.0f};
                    const D3D12_RECT sc = {0, 0, LONG(w), LONG(h)};
                    l->OMSetRenderTargets(1, &rtv, FALSE, nullptr);
                    l->RSSetViewports(1, &vp);
                    l->RSSetScissorRects(1, &sc);
                    // set again every frame: SR-lib reads the size and format on the resource (a view kept from before a
                    // resize would be stale)
                    m->sr->SetInputTexture(m->pair.Get());
                    if (!m->outputFormatSet) m->sr->SetOutputFormat(kFormat), m->outputFormatSet = true;
                    m->sr->Weave(l, vp, sc);
                    transition(l, m->woven.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COMMON);
                    transition(l, m->pair.Get(), D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COMMON);
#endif
                }
                if (SUCCEEDED(l->Close())) {
                    ID3D12CommandList* ls[] = {l};
                    m->queue->ExecuteCommandLists(1, ls);
                    m->slotValue[slot] = signalValue;
                    ok = true;
                    if (!m->loggedFirstWeave) {
                        say("[LeiaSR] weaving %ux%u (pair %ux%u)%s.", w, h, 2 * m->viewW, m->viewH, m->simulate ? ", simulated" : "");
                        m->loggedFirstWeave = true;
                    }
                }
            }
        }
    } catch (...) {
        say("[LeiaSR] the SR runtime threw while weaving.");
        ok = false;
    }
    // always signalled: Vulkan waits for this value before it reads the woven image
    try {
        m->queue->Signal(m->fence.Get(), signalValue);
        m->lastSignal = signalValue;
    } catch (...) {
    }
    if (ok && FAILED(m->device->GetDeviceRemovedReason())) {
        say("[LeiaSR] Direct3D 12 device removed (0x%08lX).", static_cast<unsigned long>(m->device->GetDeviceRemovedReason()));
        ok = false;
    }
    return ok;
}

static void __cdecl leiaSetLog(void (*log)(const char*)) { g_log = log; }

static void __cdecl leiaDestroy(void* handle) {
    try {
        delete static_cast<Leia*>(handle);
    } catch (...) {
    }
}

// The one name the game asks for. The structure is static: its functions live in this module, which the game keeps loaded
// while it uses it.
__declspec(dllexport) const void* __cdecl longshot_leia_sr_get_api(uint32_t version) {
    static const leia_sr_api_v2 api = {LEIA_SR_ABI_VERSION, 0, &leiaCreate, &leiaViewSize, &leiaResize, &leiaWeave,
                                       &leiaDestroy, &leiaSetLog};
    return version == LEIA_SR_ABI_VERSION ? static_cast<const void*>(&api) : nullptr;
}
}
