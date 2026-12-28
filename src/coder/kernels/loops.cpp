#include "api.h"

/* Tree-sitter spans arrive in pre-order. A nested function owns its own loops.
   Keep a caller-provided O(n) stack so even deeply nested trees use no recursion. */
int coder_loops_v1(const CoderEvent *events, uint32_t count, CoderFrame *scratch,
                   CoderLoops *out, uint32_t capacity) {
    if (!events || !scratch || !out || capacity < count) return 0;
    uint32_t top = 0;
    for (uint32_t i = 0; i < count; ++i) {
        const auto &event = events[i];
        if (event.start >= event.end || (i && events[i-1].start > event.start)) return 0;
        while (top && scratch[top-1].end <= event.start) --top;
        if (top && event.end > scratch[top-1].end) return 0;

        CoderFrame current{event.end, count, 0};
        if (event.definition) {
            current.owner = i;
            out[i] = {0, 0, event.line};
        } else if (top) {
            current.owner = scratch[top-1].owner;
            current.depth = scratch[top-1].depth + 1;
            if (current.owner < count) {
                auto &summary = out[current.owner];
                ++summary.count;
                if (current.depth > summary.depth) {
                    summary.depth = current.depth;
                    summary.line = event.line;
                }
            }
        }
        scratch[top++] = current;
    }
    return 1;
}
