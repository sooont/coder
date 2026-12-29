"""User-initiated updates from the stable release of this repository only."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psutil

from . import __version__
from .config import Cancelled, CoderError, digest, home, require, state

REPO = "sooont/coder"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases"
ASSET_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
LIMIT = 384 * 1024 * 1024


def version(text: str):
    require(
        isinstance(text, str)
        and re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", text),
        "无法确认正式版版本号。",
    )
    return tuple(map(int, text.split(".")))


def package_name(latest: str) -> str:
    if not getattr(sys, "frozen", False):
        return f"coder_workbench-{latest}-py3-none-any.whl"
    arch = platform.machine().lower()
    arm = arch in {"arm64", "aarch64"}
    require(
        arch in {"amd64", "x86_64"} or (sys.platform == "darwin" and arm), "当前处理器没有可用安装包。"
    )
    suffix = "arm64" if arm else "x64"
    if getattr(sys, "_coder_cli_only", False):
        return {
            "win32": "Coder-CLI-Windows-x64.exe",
            "linux": "Coder-CLI-Linux-x64",
            "darwin": f"Coder-CLI-macOS-{suffix}",
        }[sys.platform]
    folder = Path(sys.executable).resolve().parent
    if sys.platform == "win32":
        return (
            "Coder-Windows-x64-Setup.exe"
            if any(folder.glob("unins???.exe"))
            else "Coder-Windows-x64.zip"
        )
    if sys.platform == "darwin":
        return f"Coder-macOS-{suffix}.dmg"
    return "Coder-Linux-x64.deb" if folder == Path("/opt/coder") else "Coder-Linux-x64.tar.gz"


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    name: str = ""
    size: int = 0
    digest: str = ""

    @property
    def available(self):
        return version(self.version) > version(__version__)

    @property
    def url(self):
        return f"{RELEASES}/download/v{self.version}/{self.name}"

    @property
    def summary(self):
        if not self.available:
            return (
                f"Coder {__version__} 已是最新版本。"
                if self.version == __version__
                else (f"当前 Coder {__version__}，最新正式版 {self.version}，无需降级。")
            )
        return f"Coder {__version__} → {self.version}  ·  {self.size / 1048576:.1f} MiB\n{self.notes}"


def parse_release(data: dict) -> Release:
    require(
        isinstance(data, dict) and data.get("draft") is False and data.get("prerelease") is False,
        "GitHub 未返回有效的正式版。",
    )
    tag = data.get("tag_name")
    require(isinstance(tag, str) and tag.startswith("v"), "无法确认发布标签。")
    number = tag[1:]
    version(number)
    body = data.get("body")
    paragraph = body.replace("\r\n", "\n").strip().split("\n\n", 1)[0] if isinstance(body, str) else ""
    notes = " ".join(c for c in paragraph.replace("`", "").split() if c.isprintable())[:240]
    release = Release(number, notes)
    if not release.available:
        return release
    name = package_name(number)
    assets = data.get("assets")
    require(isinstance(assets, list), "安装包清单缺失。")
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    require(len(matches) == 1, f"未找到适合此安装方式的唯一文件 {name}。")
    asset = matches[0]
    size, checksum = asset.get("size"), asset.get("digest")
    require(
        asset.get("state") == "uploaded" and type(size) is int and 0 < size <= LIMIT,
        "安装包尚未上传完成或大小异常。",
    )
    require(
        isinstance(checksum, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", checksum),
        "发布文件缺少有效的 SHA-256，已停止更新。",
    )
    release = Release(number, notes, name, size, checksum[7:])
    require(asset.get("browser_download_url") == release.url, "发布文件地址不匹配，已停止更新。")
    return release


def _read(url, limit, write, cancel, transport=None, *, retry=True):
    """Use bounded HTTPS responses. Never send a model credential or a project identifier."""

    def inactive():
        if cancel and cancel.is_set():
            raise Cancelled()

    inactive()
    received = 0
    headers = {"User-Agent": f"Coder/{__version__}", "Accept-Encoding": "identity"}
    try:
        with httpx.Client(
            transport=transport,
            headers=headers,
            follow_redirects=False,
            timeout=httpx.Timeout(45, connect=12),
        ) as client:
            for _ in range(3):
                inactive()
                with client.stream("GET", url) as r:
                    if r.is_redirect and url != LATEST:
                        target = r.headers.get("location", "")
                        parsed = urlsplit(target)
                        require(
                            parsed.scheme == "https"
                            and parsed.netloc in ASSET_HOSTS
                            and "\\" not in target
                            and not parsed.fragment,
                            "下载重定向地址异常，已停止更新。",
                        )
                        url = target
                        continue
                    if r.status_code in {403, 429}:
                        raise CoderError("GitHub 暂时限制访问，请稍后重试。")
                    require(r.status_code == 200, f"GitHub 返回 HTTP {r.status_code}，请稍后重试。")
                    for chunk in r.iter_bytes(128 * 1024):
                        inactive()
                        received += len(chunk)
                        require(received <= limit, "下载内容超出大小限制。")
                        write(chunk)
                    inactive()
                    return
    except (httpx.HTTPError, ValueError) as exc:
        if retry and not received and isinstance(exc, httpx.TransportError):
            return _read(url, limit, write, cancel, transport, retry=False)
        raise CoderError("无法连接 GitHub，请检查网络后再试。") from exc
    raise CoderError("下载地址多次重定向，已停止更新。")


def check(cancel=None, *, transport=None) -> Release:
    raw = bytearray()
    _read(LATEST, 1024 * 1024, raw.extend, cancel, transport)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise CoderError("GitHub 返回了无法识别的版本信息。") from exc
    return parse_release(data)


def download(release: Release, cancel=None, progress=lambda _: None, *, transport=None) -> Path:
    require(release.available and release.name == package_name(release.version), "更新目标已失效。")
    root = state() / "updates"
    root.mkdir(mode=0o700, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix=f"v{release.version}-", dir=root)) / release.name
    checksum = hashlib.sha256()
    last = -1
    try:
        with dest.open("xb") as output:

            def write(chunk):
                nonlocal last
                checksum.update(chunk)
                output.write(chunk)
                value = output.tell() * 100 // release.size
                if value > last:
                    progress(value)
                    last = value

            _read(release.url, release.size, write, cancel, transport)
            require(
                output.tell() == release.size and checksum.hexdigest() == release.digest,
                "安装包校验失败，原版本未改动。",
            )
        return dest
    except BaseException:
        dest.unlink(missing_ok=True)
        dest.parent.rmdir()
        raise


def _verify(release: Release, path: Path):
    require(
        release.available
        and release.name == package_name(release.version)
        and path.name == release.name
        and path.is_file()
        and not path.is_symlink()
        and path.stat().st_size == release.size,
        "安装包或版本已变化，请重新检查更新。",
    )
    with path.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == release.digest,
            "安装包校验失败，原版本未改动。",
        )


def _receipt(target):
    return home() / "native" / "updates" / ("retired-" + digest(str(target)) + ".txt")


def cleanup_cli():
    """Windows releases a mapped executable only once the previous process exits."""
    target = Path(sys.executable).resolve()
    receipt = _receipt(target)
    with suppress(OSError, ValueError):
        if not receipt.is_file() or receipt.stat().st_size > 128 or receipt.is_symlink():
            return
        folder, expected = receipt.read_text(encoding="ascii").splitlines()
        if not re.fullmatch(r"\.coder-upgrade-[a-z0-9_]{8}", folder):
            return
        old = target.parent / folder / "previous.exe"
        if old.resolve(strict=True) != old or not old.is_file():
            return
        with old.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                return
        old.unlink()
        receipt.unlink()
        old.parent.rmdir()  # Only if empty. Never remove unrelated files.


def _replace_cli(path: Path, release: Release) -> str:
    target = Path(sys.executable).resolve()
    require(target.is_file() and not target.is_symlink(), "无法定位当前 CLI。")
    with tempfile.TemporaryDirectory(
        dir=target.parent, prefix=".coder-upgrade-", ignore_cleanup_errors=True
    ) as tmp:
        new = Path(tmp) / release.name
        shutil.copyfile(path, new)
        _verify(release, new)
        new.chmod(0o755)
        if os.name == "nt":
            # Windows may keep the running image mapped. Move it aside first.
            old = Path(tmp) / "previous.exe"
            with target.open("rb") as stream:
                previous = hashlib.file_digest(stream, "sha256").hexdigest()
            os.replace(target, old)
            try:
                os.replace(new, target)
            except BaseException:
                os.replace(old, target)
                raise
        else:
            os.replace(new, target)
    if os.name == "nt" and old.is_file():
        with suppress(OSError), _receipt(target).open("x", encoding="ascii") as receipt:
            receipt.write(f"{old.parent.name}\n{previous}\n")
    return f"CLI 已更新到 {release.version}，下次启动生效。"


def install(release: Release, path: Path, *, reopen=False) -> str:
    _verify(release, path)
    if release.name.startswith("Coder-CLI-"):
        return _replace_cli(path, release)
    if release.name.endswith(".whl"):
        return f'安装包已核对。请在当前 Python 环境执行 python -m pip install --upgrade "{path}"'
    if release.name.endswith(".exe"):
        folder = Path(sys.executable).resolve().parent
        binaries = {folder / "Coder.exe", folder / "coder-cli.exe"}
        for process in psutil.process_iter(["pid", "exe"]):
            executable = process.info.get("exe")
            if process.pid != os.getpid() and executable and Path(executable) in binaries:
                raise CoderError("请先保存并退出其他正在使用的 Coder 窗口或终端，再重试更新。")
        args = [
            str(path),
            "/SP-",
            "/SILENT",
            "/NORESTART",
            "/NOCLOSEAPPLICATIONS",
            "/NORESTARTAPPLICATIONS",
            f"/CODERPID={os.getpid()}",
            f"/DIR={folder}",
        ]
        if reopen:
            args.append("/CODERREOPEN=1")
    elif release.name.endswith(".dmg"):
        args = ["/usr/bin/open", str(path)]
    elif release.name.endswith(".deb") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        args = ["/usr/bin/xdg-open", str(path)]
    else:
        return f"已核对 {path}，请关闭旧版本后安装或解压。"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CODER_", "_PYI_", "PYINSTALLER_"))}
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    elif getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
    subprocess.Popen(args, cwd=path.parent, env=env, close_fds=True)
    return "已启动系统安装程序。"


def download_cli(release):
    if not sys.stderr or not sys.stderr.isatty():
        return download(release)

    def progress(percent):
        print(
            f"\r  · 正在下载 Coder {release.version}  {percent:3d}%",
            end="",
            file=sys.stderr,
            flush=True,
        )

    try:
        return download(release, progress=progress)
    finally:
        print(file=sys.stderr)


def update_cli(args):
    release = check()
    print(release.summary)
    if not release.available or args.check:
        return
    if not (args.download or args.yes) and (
        not sys.stdin.isatty() or input("下载并更新？ [y/N] ").strip().lower() not in {"y", "yes", "是"}
    ):
        return
    path = download_cli(release)
    if args.download:
        print(f"SHA-256 核对通过 · {path}")
        return
    try:
        print(install(release, path))
    except OSError as exc:
        raise CoderError(f"无法替换或启动安装包。已核对的文件保留在 {path}") from exc
