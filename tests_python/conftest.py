import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTEST_QT_API", "pyside6")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in (
        "CODER_API_KEY",
        "CODER_API_URL",
        "CODER_MODEL",
        "CODER_SOURCE",
        "CODER_CONTEXT",
        "CODER_FOCUS_HOME",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CODER_HOME", str(tmp_path / "settings"))


@pytest.fixture
def project(tmp_path):
    from coder.workspace import Local

    root = tmp_path / "sample"
    src = root / "src"
    src.mkdir(parents=True)
    (src / "calc.py").write_bytes(
        b"def average(values):\r\n    return sum(values)/len(values)\n\n# untouched\r\n"
    )
    (root / "README.md").write_text("# Small benchmark\n", encoding="utf8")
    (root / ".env").write_text("do not include", encoding="utf8")
    return Local(root)


@pytest.fixture
def profile():
    from coder.profiles import save_custom

    return save_custom("http://127.0.0.1:8000/v1", "fixture", 8192, outline=True)
