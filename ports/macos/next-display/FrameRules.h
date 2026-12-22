#pragma once
#include <stdint.h>

// The server scales one axis to fit and rounds the other to an integer.
// Accept an error strictly below one raster pixel on the rounded axis.
static inline int nd_matches_panel(uint32_t w, uint32_t h, uint32_t pw, uint32_t ph) {
    if (!w || !h || !pw || !ph)
        return 0;
    uint64_t a = (uint64_t)w * ph, b = (uint64_t)h * pw;
    return (a > b ? a - b : b - a) < (pw > ph ? pw : ph);
}

// Classification is pure so invalid payloads cannot consume a sequence.
// An inactive notification has no image and may repeat the last sequence.
enum NDDecision { ND_ACCEPT, ND_INACTIVE, ND_INVALID, ND_DUPLICATE, ND_OLD, ND_STALE };
static inline enum NDDecision nd_decide(uint64_t stream, uint64_t activeStream, int64_t last,
                                        uint32_t seq, int rgba, uint32_t w, uint32_t h,
                                        uint64_t bytes) {
    if (stream != activeStream)
        return ND_STALE;
    if (!rgba)
        return ND_INVALID;
    if (!w && !h && !bytes)
        return ND_INACTIVE;
    if (!w || !h || w > 2400 || h > 2400 || (uint64_t)w * h > 2592000 || (uint64_t)w * h * 4 != bytes)
        return ND_INVALID;
    if (seq == last)
        return ND_DUPLICATE;
    return seq < last ? ND_OLD : ND_ACCEPT;
}
