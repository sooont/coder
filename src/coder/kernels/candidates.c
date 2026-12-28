/* A conservative prefilter. The Python regexes still decide whether a line matches.
   No lookbehind, allocation, or sentinel byte beyond the supplied buffer is needed. */
#include "api.h"

enum {
    WAIT = 1, COPY = 2, ALLOC = 4, IO = 8, INDEX = 16, ALL = 31
};

static uint8_t fold(uint8_t c) {
    return c >= 'A' && c <= 'Z' ? (uint8_t)(c + ('a' - 'A')) : c;
}

static int starts(const uint8_t *at, uint32_t left, const char *literal) {
    for (uint32_t i = 0; literal[i]; ++i) {
        if (i >= left || fold(at[i]) != (uint8_t)literal[i]) return 0;
    }
    return 1;
}

/* Prefixes are intentionally short. A false positive costs one exact check. */
static uint8_t candidate(const uint8_t *p, uint32_t n) {
    if (*p >= 128) return ALL; /* preserve Unicode whitespace and case folding */
    switch (fold(*p)) {
    case 'a': return starts(p,n,"atom") ? WAIT : 0;
    case 'b': return starts(p,n,"barr") ? WAIT : starts(p,n,"box") ? ALLOC : 0;
    case 'c':
        if (starts(p,n,"cuda")) return ALLOC | COPY;
        if (starts(p,n,"ca")) return ALLOC;
        return starts(p,n,"co") || starts(p,n,"clo") ? COPY : 0;
    case 'e': return starts(p,n,"em") ? ALLOC : starts(p,n,"ex") ? IO : 0;
    case 'f': return starts(p,n,"fen") ? WAIT : starts(p,n,"fet") ? IO : 0;
    case 'j': return starts(p,n,"joi") ? WAIT : 0;
    case 'l': return starts(p,n,"loc") ? WAIT : 0;
    case 'm':
        if (starts(p,n,"mut")) return WAIT;
        if (starts(p,n,"mem")) return COPY;
        return starts(p,n,"ma") ? ALLOC : 0;
    case 'n': return starts(p,n,"new") ? ALLOC : 0;
    case 'o': return starts(p,n,"on") ? ALLOC : starts(p,n,"op") ? IO : 0;
    case 'q': return starts(p,n,"qu") ? IO : 0;
    case 'r': return starts(p,n,"re") ? IO | ALLOC : 0;
    case 's': return starts(p,n,"syn") ? WAIT : starts(p,n,"se") || starts(p,n,"sl") ? IO : 0;
    case 't': return starts(p,n,"thr") ? WAIT : starts(p,n,"to") ? COPY : 0;
    case 'v': return starts(p,n,"vec") ? ALLOC : 0;
    case 'w': return starts(p,n,"wa") ? WAIT : starts(p,n,"wr") ? IO : 0;
    case 'z': return starts(p,n,"ze") ? ALLOC : 0;
    default: return 0;
    }
}

int coder_candidates_v1(const uint8_t *text, uint32_t bytes, uint8_t *mask, uint32_t capacity) {
    if (!text || !mask || capacity < 2) return 0;
    uint32_t row = 1;
    uint8_t bits = 0, bracket = 0;
    for (uint32_t i = 0; i < bytes; ++i) {
        const uint8_t c = text[i];
        if (c == '\n') {
            mask[row] = bits;
            if (++row >= capacity) return 0;
            bits = bracket = 0;
        } else if (c == '[') {
            if (bracket) bits |= INDEX;
            bracket = 1;
        } else if (bits != ALL) {
            bits |= candidate(text + i, bytes - i);
        }
    }
    mask[row] = bits;
    return 1;
}
