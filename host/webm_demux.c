/* (stereo) A small WebM reader for the stereo movie sidecars (host/nn_video.c's movie_sbs worker, host/webm_demux.h).

   The sidecars are video-only WebM files that the movie converter writes (iw3 through FFmpeg's WebM muxer): an EBML header,
   one Segment with Info and Tracks, then Clusters of SimpleBlocks. This reads them front to back, in file order, which is
   presentation order only for streams without reordering; AV1 sidecars carry one temporal unit per block, as the decoder
   wants them. It needs no libavformat, so every build that has dav1d plays the sidecars.

   Understood: the EBML header (DocType "webm" or "matroska"), a Segment and Clusters of known or unknown size, Info's
   TimecodeScale, Tracks (the first video track: TrackNumber, CodecID, PixelWidth, PixelHeight), Cluster Timecode,
   SimpleBlock and BlockGroup/Block. Every other element is skipped by its size (SeekHead, Cues, Tags, Void, CRC-32, ...).
   Laced blocks are refused: a video track does not use lacing. Blocks of other tracks are skipped. */
#define _FILE_OFFSET_BITS 64
#include "webm_demux.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ID_EBML 0x1A45DFA3u
#define ID_DOCTYPE 0x4282u
#define ID_SEGMENT 0x18538067u
#define ID_INFO 0x1549A966u
#define ID_TIMECODE_SCALE 0x2AD7B1u
#define ID_TRACKS 0x1654AE6Bu
#define ID_TRACK_ENTRY 0xAEu
#define ID_TRACK_NUMBER 0xD7u
#define ID_TRACK_TYPE 0x83u
#define ID_CODEC_ID 0x86u
#define ID_VIDEO 0xE0u
#define ID_PIXEL_WIDTH 0xB0u
#define ID_PIXEL_HEIGHT 0xBAu
#define ID_CLUSTER 0x1F43B675u
#define ID_CLUSTER_TIMECODE 0xE7u
#define ID_SIMPLE_BLOCK 0xA3u
#define ID_BLOCK_GROUP 0xA0u
#define ID_BLOCK 0xA1u

#define UNKNOWN_SIZE UINT64_MAX
#define MAX_BLOCK ((uint64_t)64 << 20)   /* (a 3840x1080 AV1 frame is far smaller; a larger size is a damaged file) */

struct WebmDemux {
    FILE *f;
    int64_t file_size;
    int64_t first_cluster;   /* (the first Cluster's element header) */
    uint64_t scale;          /* (nanoseconds per timecode tick: Info's TimecodeScale, 1000000 when absent) */
    int64_t cluster_time;    /* (the current Cluster's Timecode, in ticks) */
    WebmVideo video;
    uint8_t *buf;
    size_t cap;
};

static int64_t tell64(FILE *f) {
#ifdef _WIN32
    return _ftelli64(f);
#else
    return (int64_t)ftello(f);
#endif
}

static int seek64(FILE *f, int64_t at) {
#ifdef _WIN32
    return _fseeki64(f, at, SEEK_SET);
#else
    return fseeko(f, (off_t)at, SEEK_SET);
#endif
}

/* An element ID (1 to 4 bytes, its length marker kept): 1, 0 at the end of the file, -1 when damaged */
static int read_id(FILE *f, uint32_t *id) {
    int c = fgetc(f);
    if (c == EOF) return 0;
    int len = 1;
    while (len <= 4 && !(c & (0x80 >> (len - 1)))) len++;
    if (len > 4) return -1;
    uint32_t v = (uint32_t)c;
    for (int i = 1; i < len; i++) {
        if ((c = fgetc(f)) == EOF) return -1;
        v = (v << 8) | (uint32_t)c;
    }
    *id = v;
    return 1;
}

/* An element size (1 to 8 bytes, its marker removed; all ones is UNKNOWN_SIZE): 1, or -1 when damaged */
static int read_size(FILE *f, uint64_t *size) {
    int c = fgetc(f);
    if (c == EOF || c == 0) return -1;
    int len = 1;
    while (!(c & (0x80 >> (len - 1)))) len++;
    uint64_t v = (uint64_t)c & (0xFFu >> len);
    int all_ones = v == (0xFFu >> len);
    for (int i = 1; i < len; i++) {
        if ((c = fgetc(f)) == EOF) return -1;
        v = (v << 8) | (uint64_t)c;
        all_ones &= c == 0xFF;
    }
    *size = all_ones ? UNKNOWN_SIZE : v;
    return 1;
}

static int read_uint(FILE *f, uint64_t size, uint64_t *out) {
    if (size > 8) return -1;
    uint64_t v = 0;
    for (uint64_t i = 0; i < size; i++) {
        int c = fgetc(f);
        if (c == EOF) return -1;
        v = (v << 8) | (uint64_t)c;
    }
    *out = v;
    return 1;
}

static int read_string(FILE *f, uint64_t size, char *out, size_t cap) {
    if (size >= cap) return -1;
    if (size && fread(out, 1, (size_t)size, f) != (size_t)size) return -1;
    out[size] = '\0';
    return 1;
}

/* Skips an element's body; one of unknown size cannot be skipped */
static int skip(WebmDemux *d, uint64_t size) {
    if (size == UNKNOWN_SIZE) return -1;
    const int64_t at = tell64(d->f);
    if (at < 0 || (uint64_t)(d->file_size - at) < size) return -1;
    return seek64(d->f, at + (int64_t)size) == 0 ? 1 : -1;
}

static int read_track_entry(WebmDemux *d, int64_t end) {
    WebmVideo v;
    memset(&v, 0, sizeof v);
    uint64_t type = 0;
    while (tell64(d->f) < end) {
        uint32_t id;
        uint64_t size, n;
        if (read_id(d->f, &id) != 1 || read_size(d->f, &size) != 1) return -1;
        if (id == ID_TRACK_NUMBER) {
            if (read_uint(d->f, size, &n) != 1) return -1;
            v.track = (int)n;
        } else if (id == ID_TRACK_TYPE) {
            if (read_uint(d->f, size, &type) != 1) return -1;
        } else if (id == ID_CODEC_ID) {
            if (read_string(d->f, size, v.codec, sizeof v.codec) != 1) return -1;
        } else if (id == ID_VIDEO) {
            const int64_t vend = tell64(d->f) + (int64_t)size;
            if (size == UNKNOWN_SIZE || vend > end) return -1;
            while (tell64(d->f) < vend) {
                if (read_id(d->f, &id) != 1 || read_size(d->f, &size) != 1) return -1;
                if (id == ID_PIXEL_WIDTH || id == ID_PIXEL_HEIGHT) {
                    if (read_uint(d->f, size, &n) != 1) return -1;
                    *(id == ID_PIXEL_WIDTH ? &v.width : &v.height) = (int)n;
                } else if (skip(d, size) != 1) {
                    return -1;
                }
            }
        } else if (skip(d, size) != 1) {
            return -1;
        }
    }
    if (type == 1 && v.track > 0 && !d->video.track) d->video = v;   /* (the first video track) */
    return 1;
}

static void fail(char *why, size_t cap, const char *what) {
    if (why && cap) snprintf(why, cap, "%s", what);
}

WebmDemux *webm_open(const char *path, char *why, size_t why_cap) {
    fail(why, why_cap, "");
    WebmDemux *d = (WebmDemux *)calloc(1, sizeof *d);
    if (!d) return NULL;
    d->scale = 1000000;
    d->f = fopen(path, "rb");   /* (UTF-8: the exe's manifest makes the process code page UTF-8, nx2/win_manifest.py) */
    if (!d->f) { fail(why, why_cap, "cannot open"); free(d); return NULL; }
    if (seek64(d->f, 0) != 0 || fseek(d->f, 0, SEEK_END) != 0 || (d->file_size = tell64(d->f)) <= 0 || seek64(d->f, 0) != 0) {
        fail(why, why_cap, "cannot read its size");
        webm_close(d);
        return NULL;
    }
    uint32_t id;
    uint64_t size;
    char doctype[16] = "";
    if (read_id(d->f, &id) != 1 || id != ID_EBML || read_size(d->f, &size) != 1 || size == UNKNOWN_SIZE) {
        fail(why, why_cap, "not an EBML file");
        webm_close(d);
        return NULL;
    }
    const int64_t header_end = tell64(d->f) + (int64_t)size;
    while (tell64(d->f) < header_end) {
        if (read_id(d->f, &id) != 1 || read_size(d->f, &size) != 1) break;
        if (id == ID_DOCTYPE) {
            if (read_string(d->f, size, doctype, sizeof doctype) != 1) break;
        } else if (skip(d, size) != 1) {
            break;
        }
    }
    if (strcmp(doctype, "webm") && strcmp(doctype, "matroska")) {
        fail(why, why_cap, "not a WebM file");
        webm_close(d);
        return NULL;
    }
    if (seek64(d->f, header_end) != 0 || read_id(d->f, &id) != 1 || id != ID_SEGMENT || read_size(d->f, &size) != 1) {
        fail(why, why_cap, "no Segment");
        webm_close(d);
        return NULL;
    }
    for (;;) {   /* (the Segment's children up to the first Cluster) */
        const int64_t at = tell64(d->f);
        if (read_id(d->f, &id) != 1 || read_size(d->f, &size) != 1) break;
        const int64_t body = tell64(d->f);
        if (id == ID_CLUSTER) {
            d->first_cluster = at;
            break;
        }
        if (id == ID_INFO || id == ID_TRACKS) {
            if (size == UNKNOWN_SIZE || (uint64_t)(d->file_size - body) < size) break;
            const int64_t end = body + (int64_t)size;
            int ok = 1;
            while (ok && tell64(d->f) < end) {
                uint32_t cid;
                uint64_t csize;
                if (read_id(d->f, &cid) != 1 || read_size(d->f, &csize) != 1) { ok = 0; break; }
                const int64_t cbody = tell64(d->f);
                if (id == ID_INFO && cid == ID_TIMECODE_SCALE) {
                    uint64_t s;
                    ok = read_uint(d->f, csize, &s) == 1 && s > 0;
                    if (ok) d->scale = s;
                } else if (id == ID_TRACKS && cid == ID_TRACK_ENTRY) {
                    ok = csize != UNKNOWN_SIZE && read_track_entry(d, cbody + (int64_t)csize) == 1;
                } else {
                    ok = skip(d, csize) == 1;
                }
            }
            if (!ok || seek64(d->f, end) != 0) break;
        } else if (skip(d, size) != 1) {
            break;
        }
    }
    if (!d->first_cluster) {
        fail(why, why_cap, "no Cluster after the tracks");
        webm_close(d);
        return NULL;
    }
    if (!d->video.track) {
        fail(why, why_cap, "no video track");
        webm_close(d);
        return NULL;
    }
    if (webm_rewind(d) != 0) {
        fail(why, why_cap, "cannot seek");
        webm_close(d);
        return NULL;
    }
    return d;
}

const WebmVideo *webm_video(const WebmDemux *d) {
    return d ? &d->video : NULL;
}

int webm_rewind(WebmDemux *d) {
    d->cluster_time = 0;
    return seek64(d->f, d->first_cluster) == 0 ? 0 : -1;
}

/* A Block or SimpleBlock's body: 1 when it is the video track's frame (in d->buf), 0 for another track, -1 when damaged */
static int read_block(WebmDemux *d, uint64_t size, size_t *out, int64_t *pts_ns) {
    if (size == UNKNOWN_SIZE || size < 4 || size > MAX_BLOCK) return -1;
    if (d->cap < size) {
        uint8_t *b = (uint8_t *)realloc(d->buf, (size_t)size);
        if (!b) return -1;
        d->buf = b, d->cap = (size_t)size;
    }
    if (fread(d->buf, 1, (size_t)size, d->f) != (size_t)size) return -1;
    const uint8_t *p = d->buf;
    int len = 1;
    while (len <= 8 && !(p[0] & (0x80 >> (len - 1)))) len++;
    if (len > 8 || (uint64_t)len + 3 > size) return -1;
    uint64_t track = p[0] & (0xFFu >> len);
    for (int i = 1; i < len; i++) track = (track << 8) | p[i];
    const int16_t rel = (int16_t)(((unsigned)p[len] << 8) | p[len + 1]);
    const uint8_t flags = p[len + 2];
    if (track != (uint64_t)d->video.track) return 0;
    if (flags & 0x06) return -1;   /* (laced) */
    const size_t head = (size_t)len + 3;
    memmove(d->buf, d->buf + head, (size_t)size - head);
    *out = (size_t)size - head;
    *pts_ns = (d->cluster_time + rel) * (int64_t)d->scale;
    return 1;
}

int webm_read(WebmDemux *d, const uint8_t **data, size_t *size, int64_t *pts_ns) {
    for (;;) {
        uint32_t id;
        uint64_t esize;
        const int r = read_id(d->f, &id);
        if (r == 0) return 0;
        if (r < 0 || read_size(d->f, &esize) != 1) return -1;
        if (id == ID_CLUSTER || id == ID_BLOCK_GROUP) {
            if (id == ID_CLUSTER) d->cluster_time = 0;
            continue;   /* (into it: its children follow) */
        }
        if (id == ID_CLUSTER_TIMECODE) {
            uint64_t t;
            if (read_uint(d->f, esize, &t) != 1 || t > INT32_MAX) return -1;
            d->cluster_time = (int64_t)t;
            continue;
        }
        if (id == ID_SIMPLE_BLOCK || id == ID_BLOCK) {
            const int b = read_block(d, esize, size, pts_ns);
            if (b < 0) return -1;
            if (b == 1) {
                *data = d->buf;
                return 1;
            }
            continue;
        }
        if (skip(d, esize) != 1) return -1;
    }
}

void webm_close(WebmDemux *d) {
    if (!d) return;
    if (d->f) fclose(d->f);
    free(d->buf);
    free(d);
}
