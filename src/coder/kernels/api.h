#ifndef CODER_KERNELS_H
#define CODER_KERNELS_H

#include <stdint.h>

#if defined(_WIN32)
#define CODER_EXPORT __declspec(dllexport)
#else
#define CODER_EXPORT __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif
/* Lines are 1-based. mask[0] is deliberately unused. */
CODER_EXPORT int coder_candidates_v1(const uint8_t *text, uint32_t bytes,
                                     uint8_t *mask, uint32_t capacity);

typedef struct {
    uint32_t start, end, line, definition;
} CoderEvent;

typedef struct {
    uint32_t count, depth, line;
} CoderLoops;

typedef struct {
    uint32_t end, owner, depth;
} CoderFrame;

CODER_EXPORT int coder_loops_v1(const CoderEvent *events, uint32_t count,
                                CoderFrame *scratch, CoderLoops *out, uint32_t capacity);
#ifdef __cplusplus
}
#endif
#endif
