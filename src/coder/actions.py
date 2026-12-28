"""Desktop and terminal actions. Model text alone never grants execution or overwrite access."""

from __future__ import annotations

import ast
import math
import operator
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

import psutil

from .config import NO_WINDOW, CoderError, require, run_local
from .editing import CONTROL
from .remote import OPTIONS, SSH, Site
from .repository import check
from .workspace import Local, relative


@dataclass
class Confirmation:
    title: str
    preview: str
    accept: str
    ready: threading.Event = field(default_factory=threading.Event)
    accepted: bool = False

    def decide(self, accept: bool):
        if not self.ready.is_set():
            self.accepted = accept
            self.ready.set()

    def wait(self, cancel):
        while not self.ready.wait(0.1):
            check(cancel)
        check(cancel)
        return self.accepted


def local_time():
    now = datetime.now().astimezone()
    return now.strftime("%Y-%m-%d %H:%M:%S (UTC%z)") + " 星期" + "一二三四五六日"[now.weekday()]


def calculate(expr: str):
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
    }

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        elif isinstance(node, ast.BinOp) and type(node.op) in ops:
            value = ops[type(node.op)](visit(node.left), visit(node.right))
        else:
            raise CoderError("计算只支持数字、括号和四则运算。")
        require(abs(value) < 10**100 and math.isfinite(value), "数值过大。")
        return value

    try:
        require(1 <= len(expr) <= 180, "算式过长或为空。")
        return str(visit(ast.parse(expr.strip(), mode="eval").body))
    except (ArithmeticError, SyntaxError, ValueError, RecursionError) as exc:
        raise CoderError("算式无法求值，请检查格式与除数。") from exc


GPU_ARGS = [
    "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu",
    "--format=csv,noheader,nounits",
]
GPU_TITLE = "GPU 编号、型号、利用率 %、已用显存 MiB、总显存 MiB、温度 °C"


def machine(project: Local):
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage(str(project.root))
    rows = [
        local_time(),
        f"{platform.system()} {platform.release()} · {platform.machine()}",
        f"CPU {psutil.cpu_count()} 逻辑核心，利用率 {psutil.cpu_percent(interval=0.15)}%",
        f"内存已用 {mem.percent}% · 可用 {mem.available / 2**30:.1f} / {mem.total / 2**30:.1f} GiB",
        f"项目磁盘已用 {disk.percent}% · 可用 {disk.free / 2**30:.1f} / {disk.total / 2**30:.1f} GiB",
    ]
    program = shutil.which("nvidia-smi")
    if program:
        try:
            rows.extend(
                [
                    GPU_TITLE,
                    run_local([program, *GPU_ARGS], timeout=6)
                    .decode("utf-8", "replace")
                    .strip()[:2400],
                ]
            )
        except CoderError:
            rows.append("无法读取 NVIDIA GPU 状态。")
    else:
        rows.append("本机没有找到 nvidia-smi。")
    return "\n".join(rows)


def remote_status(site: Site):
    # A fixed probe, independent of project browsing. Never interpolate model text into SSH.
    code = "import os,subprocess,datetime\nprint(datetime.datetime.now().astimezone().isoformat())\n"
    code += 'print("CPU",os.cpu_count(),"load",os.getloadavg(),flush=True)\n'
    code += 'p="/usr/bin/nvidia-smi"\nif os.path.isfile(p):\n subprocess.run([p]+'
    code += repr(GPU_ARGS) + ',timeout=7,check=True)\nelse:\n print("nvidia-smi unavailable")\n'
    flags = [arg for opt in OPTIONS for arg in ("-o", opt)]
    data = run_local(
        [SSH, "-T", *flags, site.host, "python3 -I -S -B -"],
        payload=code.encode(),
        timeout=20,
        message=f"{site.name} 暂时无法读取负载或 GPU 数据。",
    )
    info = data[:4800].decode("utf-8", "replace").strip().splitlines()
    return "\n".join([site.name, *info[:2], GPU_TITLE, *info[2:]])


def cluster_status(targets: list[Site]):
    """One fixed read per configured host. Return available results even if one host is down."""

    def probe(site):
        try:
            return remote_status(site)
        except CoderError as exc:
            return str(exc)

    hosts = {}
    for site in targets:
        hosts.setdefault(site.host, site)
    require(hosts, "没有可用的远程连接。")
    with ThreadPoolExecutor(max_workers=4) as pool:
        return "\n\n".join(pool.map(probe, hosts.values()))


def create(project: Local, path: str, content: str, confirm):
    rel = relative(path)
    require(
        content.strip() and len(content) <= 24_000 and not CONTROL.search(content),
        "新文件内容为空、过长或含控制字符。",
    )
    parent = PurePosixPath(rel).parent.as_posix()
    directory = project.path("" if parent == "." else parent, folder=True)
    destination = directory / PurePosixPath(rel).name
    require(not destination.exists(), "已有同名文件，请改用局部修改。")
    if not confirm(Confirmation("新建文件", str(destination) + "\n\n" + content, "确认新建")):
        return "未同意新建文件，未写入。"
    directory = project.path("" if parent == "." else parent, folder=True)
    try:
        with (directory / destination.name).open("x", encoding="utf8", newline="") as f:
            f.write(content)
    except OSError as exc:
        raise CoderError("无法新建文件，请检查路径、同名文件和写入权限。") from exc
    return f"已新建 {rel}，{len(content.encode('utf8'))} 字节。"


def _terminate(proc):
    try:
        family = psutil.Process(proc.pid).children(recursive=True)
    except psutil.Error:
        family = []
    for child in reversed(family):
        try:
            child.kill()
        except psutil.Error:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=4)


def _shell(command):
    if os.name != "nt":
        return ["/bin/sh", "-c", command]
    shell = shutil.which("pwsh.exe") or str(
        Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    return [
        shell,
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8\n$ErrorActionPreference='Stop'\n"
        + command
        + "\nif($null -ne $LASTEXITCODE){exit $LASTEXITCODE}",
    ]


def run_command(project: Local, command, confirm, cancel=None, *, timeout=120):
    require(
        isinstance(project, Local) and 0 < len(command.strip()) <= 4000 and not CONTROL.search(command),
        "请输入要运行的本机命令。",
    )
    check(cancel)
    if command.strip() in {"pwd", "Get-Location"}:
        return "当前目录 " + str(project.root)
    if command.strip() in {"python --version", "python -V"}:
        return "Coder Python " + sys.version.split()[0]
    prompt = Confirmation("请求运行本机命令", f"工作目录  {project.root}\n\n{command}", "运行命令")
    if not confirm(prompt):
        return "用户跳过了命令，未执行。"
    check(cancel)
    env = {
        k: v
        for k, v in os.environ.items()
        if not re.search(r"(?i)KEY|SECRET|PASSWORD|TOKEN|CREDENTIAL|^CODER_", k)
    }
    python = shutil.which("python")
    if not python or "microsoft\\windowsapps\\python" in python.casefold():
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env.setdefault("PYTHONUTF8", "1")
    try:
        proc = subprocess.Popen(
            _shell(command),
            cwd=project.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=NO_WINDOW,
        )
    except OSError as exc:
        raise CoderError("本机终端无法启动。") from exc
    buffer = bytearray()
    total = 0

    def drain():
        nonlocal total
        with proc.stdout:
            while chunk := proc.stdout.read1(8192):
                total += len(chunk)
                buffer.extend(chunk)
                if len(buffer) > 65536:
                    del buffer[:-65536]

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    start = time.monotonic()
    try:
        while proc.poll() is None:
            check(cancel)
            require(time.monotonic() - start < timeout, "命令执行超时，已停止。")
            time.sleep(0.06)
    finally:
        if proc.poll() is None:
            _terminate(proc)
        reader.join(timeout=1)
    prefix = "仅保留末尾输出\n" if total > 6000 else ""
    data = bytes(buffer[-6000:]).decode("utf8", "replace").strip()
    return f"退出码 {proc.returncode} · 用时 {time.monotonic() - start:.1f} 秒\n" + prefix + data
