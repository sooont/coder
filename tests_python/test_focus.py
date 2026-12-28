import json
import os
import random

import pytest

from coder import accelerator, focus, symbols
from coder.config import CoderError, digest

CASES = [
    (
        "python",
        "def f(x):\n    for i in x:\n        while i:\n            wait(i)\n            i -= 1\n",
    ),
    ("cpp", "int f(const int *p){for(int i=0;i<5;i++){memcpy(p,p,4);}return 0;}"),
    ("c", "int f(void){ char *p = malloc(4); return 0; }"),
    ("javascript", "function f(x) { while(x--) { fetch('/'); } }"),
    ("typescript", "const f = (x: number) => { while (x--) { console.log(x); } };"),
    ("tsx", "function f(x: number) { return <p>{x}</p>; }"),
    ("rust", "fn f() -> i32 { let v = Vec::new(); 1 }"),
    ("go", "package main\nfunc f() { for i := 0; i < 3; i++ { read(i) } }"),
]


@pytest.mark.parametrize("lang,code", CASES)
def test_spans_and_native_parity(lang, code):
    reference = symbols.parse(code, lang, accelerated=False)
    assert reference and reference[0].name == "f"
    assert symbols.parse(code, lang) == reference


def test_nested_owner_is_innermost():
    code = "def f(x):\n for i in x:\n  def g():\n   while True:\n    pass\n  g()\n"
    rows = symbols.parse(code, "python")
    assert [x.name for x in rows] == ["f", "g"]
    assert all("1 处循环，最深 1 层" in x.reason for x in rows)


def test_ordinary_joins_and_variable_names_do_not_imply_a_wait_or_allocation():
    code = 'def f(new):\n    new = os.path.join(root, name)\n    return "\\n".join(lines)\n'
    assert symbols.parse(code, "python")[0].score == 1
    assert symbols.parse("function f() { return path.join(a,b) }", "javascript")[0].score == 1
    assert "同步" in symbols.parse("def f(t): t.join(timeout=1)", "python")[0].reason
    assert "同步" in symbols.parse("void f() { thread.join(); }", "cpp")[0].reason
    assert "分配" in symbols.parse("function f() { return new Set() }", "javascript")[0].reason


def test_prefilter_has_no_false_negative():
    words = [
        "syncthreads",
        "threadfence",
        "atomicAdd",
        "Mutex",
        "x.lock",
        "wait",
        "x.join",
        "synchronize",
        "fence",
        "barrier",
        "memcpy",
        "memmove",
        "cudaMemcpyAsync",
        "copy_from_slice",
        "clone",
        "contiguous",
        "to_numpy",
        "to_list",
        "tolist",
        "x.to",
        "malloc",
        "calloc",
        "realloc",
        "cudaMallocAsync",
        "new",
        "empty",
        "zeros",
        "ones",
        "make",
        "Box::new",
        "Vec::new",
        "read",
        "write",
        "recv",
        "send",
        "fetch",
        "open",
        "sleep",
        "execute",
        "request",
        "query",
        "a[idx[i]]",
        "请求",
        "K",
        "λ",
        "",
    ]
    rng = random.Random(42)
    rows = [f"  {w}(data)" for w in words] + [" ".join(rng.choices(words, k=3)) for _ in range(500)]
    mask = accelerator.candidates("\n".join(rows).encode(), len(rows))
    assert symbols._hints(rows, mask) == symbols._hints(rows, None)


def test_stack_parity():
    events = [
        (0, 70, 1, True),
        (5, 40, 2, False),
        (15, 30, 3, True),
        (16, 26, 4, False),
        (32, 37, 5, False),
        (42, 65, 6, False),
    ]
    ref = symbols._py_loops(events)
    assert ref == {0: (3, 2, 5), 2: (1, 1, 4)}
    if accelerator.library():
        assert accelerator.loops(events) == ref


def populated(project):
    rel = "src/calc.py"
    source = "def work(x):\n    return sum(x)\n\ndef sink(y):\n    for i in y:\n        write(i)\n" + (
        "\n" * 2200
    )
    project.path(rel).write_bytes(source.encode())
    return rel, source


def test_line_samples_match_with_strict_budgets(project, tmp_path):
    rel, source = populated(project)
    path = tmp_path / "trace.json"
    rows = [
        {"file": rel, "line": 2, "weight": 2, "sha256": digest(source)},
        {"file": rel, "line": 6, "weight": 7},
        {"file": "missing.py", "line": 12, "weight": 1},
    ]
    path.write_text(json.dumps(rows))
    report = focus.scan(project, path)
    assert report.mapped == pytest.approx(90)
    small, large = report.budgets
    assert small.maximum == 2 and small.used == 2 and small.items[0].symbol == "work"
    assert large.items[0].symbol == "sink" and large.used == 5
    assert large.share == pytest.approx(90)
    project.path(rel).write_text("def f(): pass")
    with pytest.raises(CoderError):
        large.items[0].verify(project)
    with pytest.raises(CoderError, match="版本"):
        focus.scan(project, path)


def test_csv_and_cached_static_results(project, tmp_path):
    rel, _ = populated(project)
    trace = tmp_path / "trace.csv"
    trace.write_text(f"file,line,weight\n{rel},6,10\n")
    assert focus.scan(project, trace).mapped == 100
    static = focus.scan(project)
    assert focus.scan(project) == static
    assert static.budgets[1].items[0].share is None


def test_no_forced_overflow_when_budget_is_zero(project):
    assert all(b.maximum == 0 and not b.items for b in focus.scan(project).budgets)


def test_historical_file_drift(project, tmp_path, monkeypatch):
    rel, source = populated(project)
    data = {
        "root": str(project.root),
        "summary": {"files": 1, "lines": 2206, "definitions": 2},
        "observed": True,
        "metric": "samples",
        "mapped": 90,
        "budgets": [
            {
                "percent": 0.1,
                "maxLines": 2,
                "selected": [
                    {
                        "symbol": "work",
                        "start": 1,
                        "end": 2,
                        "line": 2,
                        "file": rel,
                        "hash": digest(source),
                        "share": 61,
                    }
                ],
            }
        ],
    }
    monkeypatch.setenv("CODER_FOCUS_HOME", str(tmp_path))
    file = tmp_path / "reports" / digest(os.path.normcase(str(project.root)))[:24] / "report.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps(data))
    assert focus.stored(project).budgets[0].share == 61
    project.path(rel).write_text("def work(x): return x")
    with pytest.raises(CoderError, match="历史热点"):
        focus.stored(project)
