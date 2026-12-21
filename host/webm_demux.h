/* (stereo) A small WebM reader for the stereo movie sidecars (host/webm_demux.c): the video track's frames, in file order,
   with their timestamps. Standard C only, so the sidecars need no libavformat in the build. */
#pragma once
#include <stddef.h>
#include <stdint.h>

typedef struct WebmDemux WebmDemux;

typedef struct {
    char codec[32];    /* the track's CodecID, e.g. "V_AV1" */
    int width, height; /* PixelWidth and PixelHeight */
    int track;         /* its TrackNumber */
} WebmVideo;

/* Opens a WebM (or Matroska) file by its UTF-8 path and reads up to its first Cluster: the header, the segment's
   TimecodeScale and the first video track. NULL when it cannot be read or has no video track; `why` (may be NULL) then
   says what was wrong. */
WebmDemux *webm_open(const char *path, char *why, size_t why_cap);
const WebmVideo *webm_video(const WebmDemux *d);
/* The video track's next frame: 1 with *data (valid until the next call), *size and *pts_ns (the block's time in
   nanoseconds), 0 at the end of the file, -1 on a damaged or unsupported file (laced blocks, an element past the end). */
int webm_read(WebmDemux *d, const uint8_t **data, size_t *size, int64_t *pts_ns);
/* Back to the first Cluster: 0, or -1 when the file cannot seek. */
int webm_rewind(WebmDemux *d);
void webm_close(WebmDemux *d);
