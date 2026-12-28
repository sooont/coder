"""A cancellable streaming client. No tools, shell calls or file writes from model output."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .config import Cancelled, CoderError, require, run_local
from .profiles import Profile

_START = threading.Lock()
MAX_REPLY = 96_000


def online(profile: Profile) -> bool:
    if not profile.health or not profile.trusted_local:
        return True
    require(
        urlsplit(profile.health).netloc == urlsplit(profile.base).netloc, "本机健康检查地址不匹配。"
    )
    try:
        with httpx.Client(timeout=3, trust_env=False, follow_redirects=False) as client:
            return client.get(profile.health).is_success
    except httpx.HTTPError:
        return False


def ensure_online(profile: Profile):
    if online(profile):
        return
    problem = "本机模型暂时不可用，请检查推理服务或隧道。项目浏览仍可使用。"
    script = Path(profile.launcher)
    require(
        os.name == "nt"
        and script.is_absolute()
        and script.suffix.lower() == ".ps1"
        and script.is_file(),
        problem,
    )
    with _START:
        if online(profile):
            return
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        run_local(
            [shell, "-NoProfile", "-NonInteractive", "-File", script, "api"],
            timeout=45,
            message=problem,
        )
        require(online(profile), problem)


class Visible:
    """Keep reasoning tags out of the transcript even across arbitrary chunk boundaries."""

    def __init__(self):
        self.buffer = ""
        self.hidden = False

    def feed(self, value: str, final=False) -> str:
        self.buffer += value
        result = ""
        while self.buffer:
            marker = "</think>" if self.hidden else "<think>"
            i = self.buffer.find(marker)
            if i >= 0:
                if not self.hidden:
                    result += self.buffer[:i]
                self.hidden = not self.hidden
                self.buffer = self.buffer[i + len(marker) :]
                continue
            hold = 0
            if not final:
                for n in range(1, len(marker)):
                    if self.buffer.endswith(marker[:n]):
                        hold = n
            cut = len(self.buffer) - hold
            if not self.hidden:
                result += self.buffer[:cut]
            self.buffer = self.buffer[cut:]
            break
        return result


def _content(obj: dict) -> tuple[str, bool]:
    if "error" in obj:
        raise CoderError("模型拒绝了请求，请检查连接、上下文长度和模型 ID。")
    choices = obj.get("choices")
    if not choices:
        return "", False
    choice = choices[0]
    part = choice.get("delta") or choice.get("message") or {}
    value = part.get("content") or ""
    if isinstance(value, list):
        value = "".join(item.get("text", "") for item in value if item.get("type") == "text")
    return value, bool(choice.get("finish_reason"))


def _status(code: int):
    if 200 <= code < 300:
        return
    reason = {
        400: "请核对模型参数或缩短上下文",
        401: "请核对 API Key",
        403: "连接没有访问权限",
        404: "请检查模型地址和模型 ID",
        413: "请缩短引用内容",
        429: "并发或配额已满，请稍后重试",
    }
    raise CoderError(f"模型接口返回 HTTP {code}，{reason.get(code, '请检查推理服务')}。")


async def _request(
    profile: Profile, body: dict, key: str, on_chunk: Callable[[str], None], transport=None
) -> str:
    headers = {"Accept": "text/event-stream, application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    timeout = httpx.Timeout(120, connect=12, write=20, pool=10)
    output = []
    visible = Visible()
    ended = False
    size = 0

    def emit(s):
        if s:
            output.append(s)
            on_chunk(s)

    async with (
        httpx.AsyncClient(
            trust_env=False, timeout=timeout, transport=transport, follow_redirects=False
        ) as client,
        client.stream(
            "POST", profile.base + "/chat/completions", json=body, headers=headers
        ) as response,
    ):
        _status(response.status_code)
        if "application/json" in response.headers.get("content-type", ""):
            data = await response.aread()
            require(len(data) < 2_000_000, "模型回复过长。")
            value, _ = _content(json.loads(data))
            emit(visible.feed(value))
            ended = True
        else:
            async for line in response.aiter_lines():
                if not line or line.startswith((":", "event:", "id:", "retry:")):
                    continue
                payload = line.removeprefix("data:").strip()
                if payload == "[DONE]":
                    ended = True
                    break
                if not payload:
                    continue
                value, done = _content(json.loads(payload))
                size += len(value)
                require(size <= MAX_REPLY, "模型回复过长，请缩小问题。")
                emit(visible.feed(value))
                if done:
                    ended = True
                    break
    require(ended, "本次回复中途断开，请重试。")
    emit(visible.feed("", final=True))
    result = "".join(output).strip()
    require(result, "模型未返回可显示的内容，请缩小问题或切换到标准档位。")
    return result


async def _cancellable(coro, cancel):
    task = asyncio.create_task(coro)
    try:
        while not task.done():
            if cancel.is_set():
                raise Cancelled()
            await asyncio.wait((task,), timeout=0.08)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def complete(
    profile: Profile,
    messages: list[dict],
    mode="default",
    on_chunk=lambda _: None,
    cancel: threading.Event | None = None,
    *,
    transport=None,
    schema=None,
) -> str:
    cancel = cancel or threading.Event()
    if cancel.is_set():
        raise Cancelled()
    ensure_online(profile)
    key = profile.key()
    if cancel.is_set():
        raise Cancelled()
    try:
        body = profile.request(messages, mode)
        if schema:
            body.update(
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "completion", "strict": True, "schema": schema},
                },
                temperature=0,
                max_tokens=min(512, body["max_tokens"]),
            )
        return asyncio.run(_cancellable(_request(profile, body, key, on_chunk, transport), cancel))
    except httpx.TimeoutException:
        raise CoderError("等待模型回复超时，草稿仍在。") from None
    except httpx.HTTPError:
        raise CoderError("无法连接模型，请检查模型地址和网络。") from None
    except (KeyError, TypeError, IndexError, AttributeError, ValueError, UnicodeError):
        raise CoderError("无法解析模型回复，请确认接口支持 Chat Completions。") from None
