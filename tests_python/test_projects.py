import base64
import json

import pytest

from coder import chat, remote
from coder.config import CoderError, asset, home
from coder.history import History, Turn
from coder.remote import Remote, Site
from coder.workspace import relative


def test_bundled_assets():
    for name in ("coder.ico", "coder.svg", "reader.py"):
        assert asset(name).is_file()


def test_local_tree(project):
    assert project.find("calc") == ["src/calc.py"]
    assert project.locate("calc.py").paths == ("src/calc.py",)
    assert project.locate("src").folder
    assert project.locate("not-here.py").paths == ()
    assert "README.md" in project.outline(project.tree())
    assert ".env" not in str(project.tree())
    (project.root / "calc.py").write_text("top level")
    assert len(project.locate("calc.py").paths) == 2
    assert project.locate("./calc.py").paths == ("calc.py",)
    assert project.locate("src/calc.py").paths == ("src/calc.py",)


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "src/../README.md",
        "../config",
        "/etc/file",
        "a/.git/config",
        r"C:\Users\other\docs",
        "a:stream",
        "x/.. ",
        "access.key",
        "x/CON",
        "x/tokens.py",
        "nul",
        "a/k\u202e.py",
        ".ssh/id_rsa",
        "x/credentials.json",
    ],
)
def test_excluded(path):
    with pytest.raises(CoderError):
        relative(path)


def test_link_block(project, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    try:
        (project.root / "link").symlink_to(outside)
    except OSError:
        pytest.skip("OS does not allow non-admin symlinks")
    with pytest.raises(CoderError):
        project.read("link")
    assert "link" not in [e.name for e in project.tree().items]


def test_outline_is_names_only(project):
    (project.root / "sample.log").write_text("log")
    (project.root / "private-stuff.py").write_text("excluded")
    (project.root / "bench.py").write_text("print(42)")
    data = chat.outline(project, project.tree())
    assert "bench.py" in data.content
    for value in ("print(42)", ".log", "private-stuff", ".env", str(project.root)):
        assert value not in data.content
    assert "Small benchmark" in chat.local_overview(project, project.tree()).content


def test_reference_is_bound_to_file_version(project, profile):
    src = project.read("src/calc.py")
    ctx = chat.reference(src, 1, 1)
    assert "def average" in ctx.content and "sum" not in ctx.content
    project.path(src.rel).write_text("changed")
    with pytest.raises(CoderError):
        ctx.verify(project)


def test_history_cannot_cross_project_or_model(tmp_path):
    store = History()
    t = Turn("问题", "回答", "引用位置")
    session = store.add("p", "m", "", t)
    assert store.load("p", "m", session) == [t]
    assert store.sessions("p", "m", "问题")[0].id == session
    assert not store.sessions("p", "other")
    for keys in [("p", "n"), ("q", "m")]:
        with pytest.raises(CoderError):
            store.load(*keys, session)
        with pytest.raises(CoderError):
            store.add(*keys, session, t)


def test_config_and_readonly_transport(monkeypatch):
    home().mkdir(parents=True)
    (home() / "remote.json").write_text(
        json.dumps(
            [
                {
                    "name": "test",
                    "host": "testhost",
                    "aliases": ["node2"],
                    "choose": True,
                    "outline": ["bench"],
                    "drafts": True,
                }
            ]
        )
    )
    site = remote.site_for("node2")
    assert site.choose and site.drafts
    assert Remote(site, "bench").outline_default
    assert not Remote(site, "other").outline_default
    assert not hasattr(Remote(site, "bench"), "write")
    called = []

    def run(argv, **kw):
        assert argv[-1] == "python3 -I -S -B -"
        assert argv[-2] == "testhost" and "StrictHostKeyChecking=yes" in argv
        first = kw["payload"].split(b"\n", 1)[0]
        data = json.loads(base64.b64decode(first.split(b'"')[1]))
        called.append(data)
        if data["op"] == "projects":
            return b'{"result":["bench","../bad",".hidden","docs"]}'
        if data["op"] == "tree":
            return b'{"result":{"items":[{"name":"hello.py","rel":"hello.py","dir":false}]}}'
        if data["op"] == "locate":
            return b'{"result":{"matches":["one/a.py","two/a.py"]}}'
        assert data["op"] == "file"
        return json.dumps({"result": {"rel": data["rel"], "text": "print(3)"}}).encode()

    monkeypatch.setattr(remote, "run_local", run)
    assert site.projects() == ["bench", "docs"]
    work = Remote(site, "bench")
    assert work.outline(work.tree()) == ["hello.py"]
    assert work.read("files/a file.py").text == "print(3)"
    assert work.locate("a.py").paths == ("one/a.py", "two/a.py")
    assert all(op["root"] == "bench" for op in called[1:])
    with pytest.raises(CoderError):
        work.read("../other.py")
    assert len(called) == 4


def test_fixed_project_boundaries():
    site = Site("test", "lab", root="demo/restricted")
    work = Remote(site)
    assert not work.drafts and not work.outline_default
    with pytest.raises(CoderError):
        Remote(site, "other")
    with pytest.raises(CoderError):
        site.projects()
    with pytest.raises(CoderError):
        Site("test", "-oHost", root="repo")
    with pytest.raises(CoderError):
        Remote(Site("test", "lab", choose=True), "../repo")
