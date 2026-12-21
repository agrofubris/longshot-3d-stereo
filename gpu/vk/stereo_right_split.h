#ifndef LONGSHOT_GPU_VK_STEREO_RIGHT_SPLIT_H
#define LONGSHOT_GPU_VK_STEREO_RIGHT_SPLIT_H
// Right-eye and eye-boundary part splitting (RX_VK_STEREO_RIGHT_SPLIT).
// Pure C++20 header with standard library includes only so it can be unit-tested standalone.

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <cstring>

namespace mkwvk::stereo_right_split {

inline bool is_ascii_space(char c) noexcept {
    return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\v' || c == '\f';
}

inline char ascii_lower(char c) noexcept {
    return (c >= 'A' && c <= 'Z') ? static_cast<char>(c + ('a' - 'A')) : c;
}

inline bool ascii_eq_icase(const char* s, size_t len, const char* lit) noexcept {
    const size_t lit_len = std::strlen(lit);
    if (len != lit_len) return false;
    for (size_t i = 0; i < len; ++i) {
        if (ascii_lower(s[i]) != lit[i]) return false;
    }
    return true;
}

inline constexpr int64_t kDefaultRightCeiling = 512;
inline constexpr int64_t kMinRightCeiling = 64;
inline constexpr int64_t kMaxRightCeiling = 1024;
inline constexpr int64_t kDefaultPassEndMin = 384;
inline constexpr uint64_t kPreCloseSegOps = 384;

/// Parses RX_VK_STEREO_RIGHT_SPLIT:
///   "0", "off", "false", "no"               -> 0 (off, old behaviour)
///   unset, empty, "1", "on", "true", "yes"  -> 1 (on, default ceiling 512)
///   positive integer N >= 64                -> clamped [64, 1024] (custom ceiling)
///   any other positive integer (2..63)      -> 1 (default ceiling 512)
///   negative or unrecognized                -> 1 (default on)
inline int parse_mode(const char* s) noexcept {
    if (!s) return 1;
    size_t len = std::strlen(s);
    size_t lo = 0;
    while (lo < len && is_ascii_space(s[lo])) ++lo;
    while (len > lo && is_ascii_space(s[len - 1])) --len;
    const char* p = s + lo;
    const size_t n = len - lo;
    if (n == 0) return 1;
    if (ascii_eq_icase(p, n, "0") || ascii_eq_icase(p, n, "off") ||
        ascii_eq_icase(p, n, "false") || ascii_eq_icase(p, n, "no"))
        return 0;
    if (ascii_eq_icase(p, n, "1") || ascii_eq_icase(p, n, "on") ||
        ascii_eq_icase(p, n, "true") || ascii_eq_icase(p, n, "yes"))
        return 1;
    // Parse non-negative decimal integer.
    int64_t val = 0;
    for (size_t i = 0; i < n; ++i) {
        if (p[i] < '0' || p[i] > '9') return 1;
        val = val * 10 + (p[i] - '0');
        if (val > kMaxRightCeiling) {
            val = kMaxRightCeiling;
        }
    }
    if (val <= 0) return 0;
    if (val < kMinRightCeiling) return 1;
    return static_cast<int>(std::clamp<int64_t>(val, kMinRightCeiling, kMaxRightCeiling));
}

/// Normalizes a runtime value (e.g. from HOS_AB) into 0 (off), 1 (default 384), or [64, 1024].
inline int normalize_mode(int v) noexcept {
    if (v <= 0) return 0;
    if (v < kMinRightCeiling) return 1;
    return static_cast<int>(std::clamp<int64_t>(v, kMinRightCeiling, kMaxRightCeiling));
}

inline int64_t right_ceiling(int mode) noexcept {
    const int m = normalize_mode(mode);
    if (m <= 0) return 0;
    return m == 1 ? kDefaultRightCeiling : static_cast<int64_t>(m);
}

inline int64_t pass_end_min(int mode) noexcept {
    const int64_t c = right_ceiling(mode);
    if (c <= 0) return 0;
    return std::min<int64_t>(kDefaultPassEndMin, c);
}

inline int64_t pre_close_min(int mode) noexcept {
    const int64_t c = right_ceiling(mode);
    if (c <= 0) return 0;
    return std::clamp<int64_t>(c / 2, 128, 256);
}

/// Whether to flush pending left-eye work before starting a long right-eye replay in eye_close().
/// Called after end_pass(cmd) while stereo_eye_right is still false, so no render pass is broken
/// and normal left-eye ub_updates flushing applies.
inline bool should_split_before_close(int mode, int64_t part_work, uint64_t seg_ops,
                                      int rec_parts, int max_parts,
                                      bool has_rec, bool before_draw, bool is_dispatch, bool dumping) noexcept {
    const int64_t min_work = pre_close_min(mode);
    if (min_work <= 0 || !has_rec || before_draw || is_dispatch || dumping) return false;
    // Always reserve at least one part slot for skip_tail_before_dispatch.
    if (rec_parts + 2 >= max_parts) return false;
    return part_work >= min_work && seg_ops >= kPreCloseSegOps;
}

/// Whether to split after a right-eye work op (called with incremented part_work).
/// Requires no pending stereo storage saves/restores (split_blocked == false).
inline bool should_split_in_right(int mode, int64_t part_work, bool pass_open,
                                  int rec_parts, int max_parts,
                                  bool has_rec, bool before_draw, bool is_dispatch,
                                  bool split_blocked, bool dumping) noexcept {
    const int64_t ceiling = right_ceiling(mode);
    if (ceiling <= 0 || !has_rec || before_draw || is_dispatch || split_blocked || dumping) return false;
    if (rec_parts + 2 >= max_parts) return false;
    if (part_work >= ceiling) return true;
    return !pass_open && part_work >= pass_end_min(mode);
}

/// Whether to flush pending work right after eye_close() finishes (stereo_eye_right is false again,
/// storage restores are done, and end_pass() already ran inside eye_close).
inline bool should_split_after_close(int mode, int64_t part_work,
                                     int rec_parts, int max_parts,
                                     bool has_rec, bool before_draw, bool is_dispatch, bool dumping) noexcept {
    const int64_t min_work = pass_end_min(mode);
    if (min_work <= 0 || !has_rec || before_draw || is_dispatch || dumping) return false;
    if (rec_parts + 2 >= max_parts) return false;
    return part_work >= min_work;
}

}  // namespace mkwvk::stereo_right_split

#endif
