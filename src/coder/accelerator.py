"""Optional local C ABI. Array lengths and lifetimes are owned by this Python call."""

from __future__ import annotations

import ctypes as ct
import os
from functools import lru_cache

from .build_native import LIBRARY

U32 = ct.c_uint32


@lru_cache(maxsize=1)
def library():
    if os.environ.get("CODER_PY_ONLY") == "1" or not LIBRARY.is_file():
        return None
    try:
        native = ct.CDLL(str(LIBRARY))
        native.coder_candidates_v1.argtypes = [ct.c_char_p, U32, ct.POINTER(ct.c_ubyte), U32]
        native.coder_candidates_v1.restype = ct.c_int
        native.coder_loops_v1.argtypes = [ct.POINTER(U32), U32, ct.POINTER(U32), ct.POINTER(U32), U32]
        native.coder_loops_v1.restype = ct.c_int
        return native
    except (OSError, AttributeError):
        return None


def candidates(text: bytes, rows: int) -> bytes | None:
    native = library()
    if native is None or len(text) >= 2**32 or not 0 < rows < 2**32 - 1:
        return None
    result = (ct.c_ubyte * (rows + 1))()
    if native.coder_candidates_v1(text, len(text), result, len(result)):
        return bytes(result)
    return None


def loops(events: list[tuple[int, int, int, bool]]):
    """Return a summary by definition event, or None to use the Python implementation."""
    n = len(events)
    native = library()
    if not native or not 0 < n < 2**30:
        return None
    data = (U32 * (n * 4))(*(word for row in events for word in row))
    scratch = (U32 * (n * 3))()
    result = (U32 * (n * 3))()
    if not native.coder_loops_v1(data, n, scratch, result, n):
        return None
    return {i: tuple(result[3 * i : 3 * i + 3]) for i, event in enumerate(events) if event[3]}
