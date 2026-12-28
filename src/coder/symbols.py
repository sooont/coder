"""Function spans and conservative inspection hints derived from a syntax tree."""

from __future__ import annotations

import importlib
import re
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from pathlib import PurePosixPath

from tree_sitter import Language, Parser, Query, QueryCursor

from . import accelerator

EXTENSIONS = {
    "python": "py pyw",
    "c": "c",
    "cpp": "cc cpp cxx cu cuh h hpp hxx",
    "javascript": "js jsx mjs cjs",
    "typescript": "ts mts cts",
    "tsx": "tsx",
    "go": "go",
    "rust": "rs",
}
LANG = {"." + ext: name for name, group in EXTENSIONS.items() for ext in group.split()}
DEFS = {
    "function_definition",
    "function_item",
    "function_declaration",
    "method_definition",
    "method_declaration",
    "generator_function_declaration",
    "arrow_function",
    "function_expression",
}
LOOPS = {
    "for_statement",
    "for_in_statement",
    "for_of_statement",
    "range_based_for_statement",
    "for_range_loop",
    "while_statement",
    "do_statement",
    "loop_expression",
    "for_expression",
    "while_expression",
    "list_comprehension",
    "generator_expression",
}
RISK = (
    (
        "同步与等待",
        7,
        re.compile(
            r"syncthreads|threadfence|atomic\w*|mutex|\.lock\(|\bwait\(|"
            r"synchronize|\.join\(\s*(?=\)|timeout\s*=)|fence\(|barrier\(",
            re.IGNORECASE,
        ),
    ),
    (
        "数据搬运",
        6,
        re.compile(
            r"\b(?:memcpy|memmove|cudaMemcpy\w*|copy_from_slice|clone|contiguous|"
            r"to_numpy|to_list|tolist|\.to)\s*\("
        ),
    ),
    (
        "分配线索",
        5,
        re.compile(
            r"\bnew(?=\s+[\w:])|\b(?:malloc|calloc|realloc|cudaMalloc\w*|"
            r"empty|zeros|ones|make|new)(?=\s*\()"
        ),
    ),
    (
        "外部等待",
        4,
        re.compile(r"\b(?:read|write|recv|send|fetch|open|sleep|execute|request|query)\s*\("),
    ),
    ("间接寻址", 3, re.compile(r"\[[^\]\n]{0,80}\[[^\]\n]+\]")),
)


@dataclass(frozen=True)
class Symbol:
    name: str
    first: int
    last: int
    line: int
    score: float
    reason: str
    partial: bool

    @property
    def size(self):
        return self.last - self.first + 1


@lru_cache(maxsize=12)
def _language(name: str):
    pkg = "typescript" if name == "tsx" else name
    module = importlib.import_module("tree_sitter_" + pkg)
    fn = "language_" + name if pkg == "typescript" else "language"
    return Language(getattr(module, fn)())


def language(rel: str):
    return LANG.get(PurePosixPath(rel).suffix.lower())


def _name(node):
    name = node.child_by_field_name("name")
    if name is None and node.type in ("arrow_function", "function_expression") and node.parent:
        name = node.parent.child_by_field_name("name") or node.parent.child_by_field_name("key")
    child = node.child_by_field_name("declarator")
    while name is None and child is not None:
        name = child.child_by_field_name("name")
        if name is None and child.type in (
            "identifier",
            "field_identifier",
            "operator_name",
            "qualified_identifier",
        ):
            name = child
        child = child.child_by_field_name("declarator")
    return name.text.decode("utf-8", "replace")[:160] if name is not None else ""


@lru_cache(maxsize=12)
def _query(lang: str):
    grammar = _language(lang)
    patterns = []
    for group, names in (("def", DEFS), ("loop", LOOPS)):
        for kind in sorted(names):
            if grammar.id_for_node_kind(kind, True) is not None:
                patterns.append(f"({kind}) @{group}")
    return Query(grammar, "\n".join(patterns))


def _py_loops(events):
    summary, stack = {}, []
    for i, (start, end, line, definition) in enumerate(events):
        while stack and stack[-1][0] <= start:
            stack.pop()
        if definition:
            owner, depth = i, 0
            summary[i] = (0, 0, line)
        elif stack:
            _, owner, depth = stack[-1]
            depth += 1
            if owner is not None:
                count, peak, anchor = summary[owner]
                summary[owner] = (count + 1, max(peak, depth), line if depth > peak else anchor)
        else:
            owner, depth = None, 0
        stack.append((end, owner, depth))
    return summary


# Only candidate lines go through Python's exact regex. Both paths use the same rules.
MASKS = [
    re.compile(b"[" + bytes(n for n in range(1, 32) if n & (1 << i)) + b"]") for i in range(len(RISK))
]


def _hints(rows, mask):
    result = []
    for i, (_, _, regex) in enumerate(RISK):
        matches = []
        indices = (m.start() for m in MASKS[i].finditer(mask)) if mask else range(1, len(rows) + 1)
        for line in indices:
            text = rows[line - 1].lstrip()
            if not text.startswith(("#", "//", "/*", "* ")) and regex.search(text):
                matches.append(line)
        result.append(matches)
    return result


def _inspect(node, name, loops, hints):
    first = node.start_point.row + 1
    last = node.end_point.row + (1 if node.end_point.column else 0)
    count, nested, sample = loops
    notes = [f"{count} 处循环，最深 {nested} 层"] if count else []
    score = 1 + min(count, 8) + 4 * max(0, nested - 1)
    for (label, weight, _), positions in zip(RISK, hints):
        i = bisect_left(positions, first)
        if i < len(positions) and positions[i] <= last:
            line = positions[i]
            if not notes or len(notes) == 1 and count:
                sample = line
            notes.append(f"{label} L{line}")
            score += weight
    partial = node.has_error
    if partial:
        score *= 0.6
        notes.append("语法恢复，需核对范围")
    return Symbol(
        name, first, last, sample, score, " · ".join(notes[:4]) or "普通函数，待采样", partial
    )


def parse(text: str, lang: str, *, accelerated=True) -> list[Symbol]:
    data = text.encode()
    tree = Parser(_language(lang)).parse(data)
    captures = QueryCursor(_query(lang)).captures(tree.root_node)
    if not captures.get("def"):
        return []
    nodes = sorted(
        (n for group in captures.values() for n in group if n.end_byte > n.start_byte),
        key=lambda n: (n.start_byte, -n.end_byte, n.type),
    )
    events = [(n.start_byte, n.end_byte, n.start_point.row + 1, n.type in DEFS) for n in nodes]
    loops = accelerator.loops(events) if accelerated else None
    if loops is None:
        loops = _py_loops(events)
    rows = text.split("\n")
    hints = _hints(rows, accelerator.candidates(data, len(rows)) if accelerated else None)
    found = []
    for i, stats in loops.items():
        node = nodes[i]
        if name := _name(node):
            found.append(_inspect(node, name, stats, hints))
    return found
