import pytest

from coder.config import CoderError
from coder.editing import Preview, Selection, undo_write
from coder.guards import list_guards, protect, release


def test_protected_lines_follow_other_edits_and_undo(project):
    src = project.read("src/calc.py")
    protect(project, Selection(src, 2, 2), "精度经过验证")
    with pytest.raises(CoderError, match="精度"):
        Preview(Selection(src, 2, 2), "    return 0").write(project)
    assert project.read(src.rel) == src
    after = Preview(Selection(src, 1, 1), "# explanation\n" + src.lines[0]).write(project)
    (guard,) = list_guards(after)
    assert not guard.stale and guard.first == guard.last == 3
    restored = undo_write(project, after, src)
    (guard,) = list_guards(restored)
    assert guard.first == guard.last == 2 and not guard.stale
    release(restored, guard)
    assert not list_guards(restored)


def test_external_edits_require_deliberate_review(project):
    src = project.read("src/calc.py")
    protect(project, Selection(src, 1, 2))
    project.path(src.rel).write_text("# changed elsewhere\n" + src.text)
    current = project.read(src.rel)
    (guard,) = list_guards(current)
    assert guard.stale
    with pytest.raises(CoderError, match="外部改动"):
        Preview(Selection(current, 1, 1), "# different").write(project)
    assert project.read(src.rel) == current
    release(current, guard)
    Preview(Selection(current, 1, 1), "# approved").write(project)


def test_failed_save_leaves_guards_unchanged(project, monkeypatch):
    import os

    src = project.read("src/calc.py")
    protect(project, Selection(src, 2, 2))

    def fail(*_):
        raise PermissionError("file locked")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(CoderError):
        Preview(Selection(src, 1, 1), "# explanation\n" + src.lines[0]).write(project)
    (guard,) = list_guards(src)
    assert guard.first == 2 and not guard.stale
