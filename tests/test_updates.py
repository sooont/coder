import hashlib
import io
import sys
import threading
from dataclasses import replace

import httpx
import pytest

from coder import __version__, cli, updates
from coder.config import Cancelled, CoderError, state

BODY = b"test asset\n"
DIGEST = hashlib.sha256(BODY).hexdigest()
FUTURE = "99.12.3"


def metadata():
    name = updates.package_name(FUTURE)
    return {
        "tag_name": "v" + FUTURE,
        "draft": False,
        "prerelease": False,
        "body": "Release notes",
        "assets": [
            {
                "name": name,
                "size": len(BODY),
                "state": "uploaded",
                "browser_download_url": f"{updates.RELEASES}/download/v{FUTURE}/{name}",
                "digest": "sha256:" + DIGEST,
            }
        ],
    }


def test_semantic_versions_and_old_builds():
    assert updates.version("0.11.0") > updates.version("0.9.9")
    assert updates.version("1.0.0") > updates.version("0.99.9")
    for tag in ("v0.0.1", "v" + __version__):
        old = updates.parse_release(metadata() | {"tag_name": tag, "assets": []})
        assert not old.available
        with pytest.raises(CoderError):
            updates.download(old)


@pytest.mark.parametrize(
    "invalid",
    [
        {"tag_name": "v1.2.3-rc1"},
        {"tag_name": "v00.1.0"},
        {"tag_name": "v3.2.1/../"},
        {"tag_name": None},
        {"draft": True},
        {"prerelease": True},
        {"assets": []},
    ],
)
def test_reject_release(invalid):
    with pytest.raises(CoderError):
        updates.parse_release(metadata() | invalid)


@pytest.mark.parametrize(
    "invalid",
    [
        {"name": "other.exe"},
        {"browser_download_url": "https://example.org/bad"},
        {"state": "pending"},
        {"digest": None},
        {"digest": "sha256:no"},
        {"size": 0},
        {"size": updates.LIMIT + 1},
    ],
)
def test_reject_wrong_asset(invalid):
    data = metadata()
    data["assets"][0].update(invalid)
    with pytest.raises(CoderError):
        updates.parse_release(data)


def test_update_with_official_cdn_and_credentials_separate(monkeypatch):
    monkeypatch.setenv("CODER_API_KEY", "private-model-secret")
    seen = []

    def handler(request):
        assert request.method == "GET" and "authorization" not in request.headers
        assert "private-model-secret" not in str(request.headers)
        seen.append(request.url.host)
        if str(request.url) == updates.LATEST:
            return httpx.Response(200, json=metadata())
        if request.url.host == "github.com":
            return httpx.Response(
                302, headers={"Location": "https://release-assets.githubusercontent.com/package"}
            )
        return httpx.Response(200, content=BODY)

    transport = httpx.MockTransport(handler)
    release = updates.check(transport=transport)
    progress = []
    path = updates.download(release, progress=progress.append, transport=transport)
    assert progress[-1] == 100
    assert path.read_bytes() == BODY and seen == [
        "api.github.com",
        "github.com",
        "release-assets.githubusercontent.com",
    ]
    path.write_bytes(b"X" * len(BODY))
    with pytest.raises(CoderError, match="校验"):
        updates.install(release, path)


@pytest.mark.parametrize(
    "bad",
    [
        "https://github.com.other.invalid/program",
        "http://release-assets.githubusercontent.com/hijack",
        "https://release-assets.githubusercontent.com@other.invalid/asset",
        "file:///tmp/file.exe",
    ],
)
def test_forbidden_redirect(bad):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(302, headers={"Location": bad})

    with pytest.raises(CoderError):
        updates.download(updates.parse_release(metadata()), transport=httpx.MockTransport(handler))
    assert len(seen) == 1 and not list((state() / "updates").iterdir())


@pytest.mark.parametrize("content", [b"", b"tampered!!!", BODY + b"x"])
def test_no_partial_download(content):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=content))
    with pytest.raises(CoderError):
        updates.download(updates.parse_release(metadata()), transport=transport)
    assert not list((state() / "updates").iterdir())


def test_cancel_download_cleans_partial_package():
    event = threading.Event()
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=BODY))
    with pytest.raises(Cancelled):
        updates.download(
            updates.parse_release(metadata()), event, lambda _: event.set(), transport=transport
        )
    assert not list((state() / "updates").iterdir())


def test_update_is_never_implicit(monkeypatch, capsys):
    future = updates.parse_release(metadata())
    monkeypatch.setattr(updates, "check", lambda: future)
    monkeypatch.setattr(updates, "download", lambda *a: pytest.fail("unexpected download"))
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    assert cli.main(["update", "--check"]) == 0
    assert cli.main(["update"]) == 0
    assert FUTURE in capsys.readouterr().out


def test_check_retries_connect_failure_once_and_keeps_one_paragraph():
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ConnectError("connection reset", request=request)
        return httpx.Response(200, json=metadata() | {"body": "First `command`\r\n\r\n## Table"})

    release = updates.check(transport=httpx.MockTransport(handler))
    assert len(attempts) == 2 and release.notes == "First command"


def test_progress_only_for_interactive_terminal(monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(sys, "stderr", output)
    monkeypatch.setattr(output, "isatty", lambda: True)

    def fake_download(release, progress=None):
        if progress:
            progress(45)
            progress(100)
        return release.name

    monkeypatch.setattr(updates, "download", fake_download)
    release = updates.parse_release(metadata())
    assert updates.download_cli(release) == release.name
    assert "45%" in output.getvalue() and output.getvalue().endswith("100%\n")
    redirected = io.StringIO()
    monkeypatch.setattr(sys, "stderr", redirected)
    assert updates.download_cli(release) == release.name
    assert not redirected.getvalue()


def test_standalone_updates_its_own_file_and_keeps_siblings(monkeypatch, tmp_path):
    target = tmp_path / "coder"
    target.write_bytes(b"old")
    sibling = tmp_path / "coder.previous"
    sibling.write_bytes(b"do not overwrite")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_coder_cli_only", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(target))
    release = updates.parse_release(metadata())
    path = tmp_path / release.name
    path.write_bytes(BODY)
    with pytest.raises(CoderError):
        updates.install(replace(release, digest="0" * 64), path)
    assert target.read_bytes() == b"old"
    updates.install(release, path)
    assert target.read_bytes() == BODY
    assert sibling.read_bytes() == b"do not overwrite"


def test_install_windows_only_after_verification(tmp_path, monkeypatch):
    name = "Coder-Windows-x64-Setup.exe"
    monkeypatch.setattr(updates, "package_name", lambda _: name)
    calls = []
    monkeypatch.setattr(
        updates.subprocess, "Popen", lambda args, **kwargs: calls.append((args, kwargs))
    )
    release = updates.parse_release(metadata())
    path = tmp_path / name
    path.write_bytes(BODY)
    updates.install(release, path, reopen=True)
    args, options = calls[0]
    assert args[0] == str(path) and "/CODERREOPEN=1" in args
    assert "/NOCLOSEAPPLICATIONS" in args and "/NORESTART" in args
    assert not options.get("shell") and options["cwd"] == tmp_path


def test_retired_executable_cleanup_is_scoped_and_checks_its_contents(tmp_path, monkeypatch):
    target = tmp_path / "coder.exe"
    target.write_bytes(b"installed")
    monkeypatch.setattr(sys, "executable", str(target))
    directory = tmp_path / ".coder-upgrade-test_213"
    directory.mkdir()
    old = directory / "previous.exe"
    old.write_bytes(BODY)
    keep = directory / "mine.txt"
    keep.write_bytes(b"keep me")
    receipt = updates._receipt(target.resolve())
    receipt.parent.mkdir(parents=True, exist_ok=True)
    for invalid in ["../elsewhere\n" + DIGEST, directory.name + "\n" + "0" * 64]:
        receipt.write_text(invalid, encoding="ascii")
        updates.cleanup_cli()
        assert old.read_bytes() == BODY
    receipt.write_text(directory.name + "\n" + DIGEST, encoding="ascii")
    updates.cleanup_cli()
    assert not old.exists() and not receipt.exists()
    assert keep.read_bytes() == b"keep me" and target.read_bytes() == b"installed"


def test_windows_installer_leaves_a_second_running_session_alone(tmp_path, monkeypatch):
    from types import SimpleNamespace

    name = "Coder-Windows-x64-Setup.exe"
    other = SimpleNamespace(pid=-1, info={"exe": str(tmp_path / "Coder.exe")})
    monkeypatch.setattr(updates.psutil, "process_iter", lambda _: [other])
    monkeypatch.setattr(sys, "executable", str(tmp_path / "coder-cli.exe"))
    monkeypatch.setattr(updates, "package_name", lambda _: name)
    monkeypatch.setattr(updates.subprocess, "Popen", lambda *_a, **_k: pytest.fail("unexpected launch"))
    release = updates.parse_release(metadata())
    path = tmp_path / name
    path.write_bytes(BODY)
    with pytest.raises(CoderError, match="保存并退出"):
        updates.install(release, path)
