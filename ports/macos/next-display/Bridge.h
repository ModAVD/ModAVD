#pragma once
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef void (*NDNotify)(void *);
typedef struct {
    void *owned;
    const uint8_t *bytes;
    uint32_t width, height, rotation, seq;
    uint64_t epoch, geometry;
    uint32_t panelWidth, panelHeight;
    int32_t active;
#ifdef ND_TESTING
    int32_t stamp;
#endif
} NDFrame;
typedef struct {
    uint64_t epoch, received, valid, invalid, duplicates, superseded, gaps, geometry, first_seq;
    uint32_t state, reason, booted, auth_refused, hint, latest_seq, latest_rot;
} NDStats;
#ifdef ND_TESTING
typedef struct {
    double cpu;
    uint64_t rss, footprint;
    uint32_t brew;
} NDResources;
#endif
// Lifecycle calls are serialized and drain all outstanding RPCs before
// start/stop/close. Input is FIFO. Orientation probes and text may run on
// separate workers. take/stats are safe on the UI thread. The callback
// only signals work, and its context must remain live until close returns.
// Read a loopback port and credential from the parent pipe. The caller owns fd.
void *nd_open(int fd, NDNotify callback, void *context);
// Attached sessions start with input denied. Install a gate before publishing
// the client to the UI. The gate also guards queued RPCs during revocation.
void *nd_open_attached(uint16_t port, const char *credential, NDNotify callback, void *context);
typedef int (*NDAuthorize)(void *, int release);
void nd_set_ime(void *client, int fd);
void nd_set_authorizer(void *client, NDAuthorize gate, void *context);
int nd_start(void *client);
int nd_verify_orientation(void *client, uint64_t epoch, uint64_t geometry);
void nd_stop(void *client);
void nd_close(void *client);
// Successful take transfers frame ownership. Release it exactly once after upload.
int nd_take(void *client, NDFrame *frame);
void nd_release(NDFrame *frame);
NDStats nd_stats(void *client);
int nd_touch(void *client, int32_t x, int32_t y, int32_t pressure, uint64_t epoch,
             uint64_t geometry);
typedef struct {
    int32_t id, x, y, pressure;
} NDContact;
// A gesture update is a single transaction. Lift every contact explicitly.
int nd_contacts(void *client, const NDContact *points, size_t count, uint64_t epoch,
                uint64_t geometry);
int nd_rotate(void *client, int32_t quarterTurns, uint64_t epoch, uint64_t geometry);
int nd_key(void *client, int32_t code, int32_t down, uint64_t epoch);
int nd_commit(void *client, const char *utf8, uint64_t epoch);
#ifdef ND_TESTING
NDResources nd_resources(void);
#endif
// The listener owns its client until nd_listener_close. All UI calls are
// serialized on main. Complete the normal input/control drain before close.
typedef struct {
    void *client;
    int granted, reveal, hide, closing, paused;
} NDListenerEvent;
void *nd_listen(const char *id, const char *manifest, NDNotify callback, void *context,
                const char **error);
NDListenerEvent nd_listener_event(void *listener);
void nd_listener_frame(void *listener, int ready);
void nd_listener_stopping(void *listener);
void nd_listener_close(void *listener);
#ifdef __cplusplus
}
#endif
