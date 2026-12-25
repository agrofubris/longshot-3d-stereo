/* (longshot) The headset's choices as plain functions (gpu/vk/vk_headset.cpp, vk_headset_picture.cpp): where the OpenXR loader
   is looked for, where the screen stands, which copy of the game's picture is written and shown, what a session state asks for,
   which queue the session is on. No Vulkan and no OpenXR:
   gpu/vk/tests/headset/headset_rules.cpp compiles them as they are. Metres, right-handed, x right, y up, -z ahead, as OpenXR's spaces. */
#pragma once

#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

namespace mkwvk::headset_rules {

struct Vec3 {
    float x = 0, y = 0, z = 0;
};
struct Quat {
    float x = 0, y = 0, z = 0, w = 1;
};
struct Pose {
    Quat turn;
    Vec3 place;
};

/// q's turn of v
inline Vec3 rotate(const Quat& q, const Vec3& v) {
    const Vec3 t{2 * (q.y * v.z - q.z * v.y), 2 * (q.z * v.x - q.x * v.z), 2 * (q.x * v.y - q.y * v.x)};
    return {v.x + q.w * t.x + q.y * t.z - q.z * t.y, v.y + q.w * t.y + q.z * t.x - q.x * t.z,
            v.z + q.w * t.z + q.x * t.y - q.y * t.x};
}

/// Whether an eye's view is turned from the head's (a canted display): more than about a degree
inline bool eye_turned(const Quat& eye) { return std::fabs(eye.w) < 0.99996f; }

// ---- the loader ----

/// Where the OpenXR loader is looked for, in this order (vk_headset.cpp open_loader): a bare name is the system's search, a
/// path the one every build puts beside the game (tools.lock's openxr). Windows has no system loader, and its search starts in
/// the executable's folder, where that one is. Linux's own comes first, the one its runtimes (Monado, WiVRn, SteamVR) are
/// set up with, and the game's only when the system has none.
inline std::vector<std::string> loader_places(const std::string& game_folder, bool windows) {
    const std::string name = windows ? "openxr_loader.dll" : "libopenxr_loader.so.1";
    if (game_folder.empty()) return {name};   // (the game folder not told: the name once, never opened twice)
    return {name, game_folder + name};
}

/// Whether a place is a bare name, for the system's search (Windows: LoadLibraryEx's default folders), not a path (whose
/// own folder is searched too for what it needs)
inline bool by_name(const std::string& place) { return place.find_first_of("\\/") == std::string::npos; }

/// The loader's entry point (xrGetInstanceProcAddr) from the first of places that gives one: open(place) a library or
/// none, entry(library) its entry point or none; a library that opens without one (another program's file of that name)
/// is let go (close) and the search goes on
template <class Entry, class Open, class Get, class Close>
inline Entry first_loader(const std::vector<std::string>& places, Open open, Get entry, Close close) {
    for (const std::string& at : places) {
        const auto m = open(at);
        if (!m) continue;
        if (const Entry e = entry(m)) return e;
        close(m);
    }
    return Entry{};
}

// ---- the screen ----

constexpr float kScreenMetres = 3.5f;             // how far ahead of the head it stands
constexpr float kScreenHalfWidth = 0.70020754f;   // tan 35 degrees: it is 70 degrees wide from there

/// The screen set in front of a head: level and upright, at the head's height, whatever its pitch and roll (looking straight
/// up or down: the way the top or the bottom of the head then points)
inline Pose screen_place(const Pose& head, float metres = kScreenMetres) {
    Vec3 ahead = rotate(head.turn, {0, 0, -1});
    float flat = std::hypot(ahead.x, ahead.z);
    if (flat < 0.05f) {
        const Vec3 top = rotate(head.turn, {0, ahead.y > 0 ? -1.0f : 1.0f, 0});
        ahead = top, flat = std::hypot(top.x, top.z);
    }
    ahead = {ahead.x / flat, 0, ahead.z / flat};
    const float yaw = std::atan2(-ahead.x, -ahead.z);
    return {{0, std::sin(yaw / 2), 0, std::cos(yaw / 2)},
            {head.place.x + ahead.x * metres, head.place.y, head.place.z + ahead.z * metres}};
}

struct Size {
    float w = 0, h = 0;
};
/// The screen's size for a picture of w x h square pixels
inline Size screen_size(uint32_t w, uint32_t h, float width = 2 * kScreenMetres * kScreenHalfWidth) {
    return {width, width * (float)h / (float)w};
}

// ---- Stereo 3D on the screen (the stereo port): a picture for each eye, the screen's size and distance the player's ----

/// The rows' values (Headset screen size, degrees; Headset screen distance, tenths of a metre) as the screen's metres; one
/// out of its range (no settings yet) is the flat screen's own
inline float screen_metres(int tenths) { return tenths >= 10 && tenths <= 100 ? (float)tenths / 10.0f : kScreenMetres; }
inline float screen_width(int degrees, float metres) {
    return 2 * metres * (degrees >= 20 && degrees <= 140 ? std::tan((float)degrees / 2 / 57.29578f) : kScreenHalfWidth);
}
/// The screen where it stands, moved along the way it faces to another distance from the head it was set in front of
inline Pose screen_moved(const Pose& screen, float from, float to) {
    const Vec3 ahead = rotate(screen.turn, {0, 0, -1});
    return {screen.turn, {screen.place.x + ahead.x * (to - from), screen.place.y + ahead.y * (to - from), screen.place.z + ahead.z * (to - from)}};
}
constexpr float kEyesMetres = 0.063f;   // (a grown-up's eyes, on average, until the runtime has told the player's)
/// How far apart the two eyes' pictures of something infinitely far may be on a screen this wide, of its width: as far as the
/// eyes themselves are, which look straight ahead at it then. Further, and they would have to turn outwards. eyes: metres,
/// what the runtime tells; one no head has counts as kEyesMetres
inline float depth_limit(float eyes, float width) {
    return width > 0 ? (eyes >= 0.045f && eyes <= 0.08f ? eyes : kEyesMetres) / width : 0;
}
/// The Eye separation row's share (k, the packing crops each eye by it: the picture then shows k / (1 - k)) held to that limit
inline float depth_held(float k, float limit) { return std::fmin(k, limit / (1 + limit)); }
/// A 3D movie's depth is in its pictures: what is farthest there lies kMovieFar of the width behind the screen (1.04 % at most,
/// measured in 9 of them, 2026-12-25). The share of the width each eye's picture is cropped by, on opposite sides, for
/// that to come to the limit on a wide screen; 0 while it is within it
constexpr float kMovieFar = 0.0105f;
inline float movie_crop(float limit) { return limit < kMovieFar ? (kMovieFar - limit) / (1 - limit) : 0; }
/// The part of a pair's picture an eye's is: its left half the left eye's, its right half the right one's
struct Half {
    uint32_t x, w;
};
inline Half pair_half(uint32_t x, uint32_t w, int eye) { return {x + (eye ? w / 2 : 0), w / 2}; }

// ---- the copies of the game's picture: each is done at a value of the replay's timeline (0: none in it) ----

/// The newest one the GPU has done (done: the timeline now); -1 none
inline int newest_slot(const uint64_t* values, int n, uint64_t done) {
    int k = -1;
    for (int i = 0; i < n; i++)
        if (values[i] && values[i] <= done && (k < 0 || values[i] > values[k])) k = i;
    return k;
}
/// The one the next picture goes into: empty or done, and neither being read (reading, -1 none) nor the newest done, so the
/// headset always has one to show. The lowest, so no more are made than are used; -1 none (that picture is left out)
inline int free_slot(const uint64_t* values, int n, uint64_t done, int reading) {
    const int newest = newest_slot(values, n, done);
    for (int i = 0; i < n; i++)
        if (i != reading && i != newest && values[i] <= done) return i;
    return -1;
}

// ---- the session ----

enum class Act { None, Begin, End, Quit };
/// What a session state (XrSessionState's number) asks for. Quit: the headset is over for this run
inline Act session_act(int state) {
    switch (state) {
    case 2: return Act::Begin;   // READY
    case 6: return Act::End;     // STOPPING
    case 7:                      // LOSS_PENDING
    case 8: return Act::Quit;    // EXITING
    default: return Act::None;
    }
}
/// Whether the screen is set in front of the head again: the headset was taken off and put on (SYNCHRONIZED comes on the way)
inline bool session_places(int state) { return state == 3; }

/// The first of want that have has, in want's order; none when it has none of them
template <class T>
inline T pick(const std::vector<T>& want, const std::vector<T>& have, T none) {
    for (const T& w : want)
        for (const T& h : have)
            if (w == h) return w;
    return none;
}

/// The runtime's list of Vulkan extensions: names with a space between them, a 0 at the end
inline std::vector<std::string> words(const std::string& list) {
    std::vector<std::string> out;
    for (size_t at = 0; at < list.size();) {
        size_t end = at;
        while (end < list.size() && list[end] != ' ' && list[end]) end++;
        if (end > at) out.push_back(list.substr(at, end - at));
        at = end + 1;
    }
    return out;
}

/// The session's own queue in the replay's family: the next after the taken ones (the replay's, and the present gate's), when the
/// family has it; -1 none (the session then shares the replay's queue and its lock)
inline int session_queue(uint32_t family_queues, uint32_t taken) { return taken < family_queues ? (int)taken : -1; }

}  // namespace mkwvk::headset_rules
