"""OpenAI-compatible connections. Secrets stay in the user's credential mechanism."""

from __future__ import annotations

import base64
import ctypes
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .config import CoderError, digest, home, read_json, require, run_local, save_settings, settings

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
MODES = {"default": "标准", "low": "快速", "check": "复核"}
WINDOWS_VAULT = os.name == "nt"
_session_keys: dict[tuple[Path, str], str] = {}


def endpoint(value: str) -> str:
    base = value.strip().rstrip("/").removesuffix("/chat/completions")
    try:
        url = urlsplit(base)
        valid = url.hostname and not (url.username or url.password or url.fragment or url.query)
        valid = valid and (url.scheme == "https" or (url.scheme == "http" and url.hostname in LOOPBACK))
        valid = valid and url.port != 0 and not re.search(r"[\s\\@?#\x00-\x1f]", base)
    except ValueError:
        valid = False
    require(valid, "请使用 HTTPS 模型地址或本机 HTTP 地址，不含密钥、参数和片段。")
    return base


def _protect(data: bytes, binding: str, encrypt: bool) -> bytes:
    """Windows CurrentUser DPAPI, compatible with the previous Coder profile."""
    require(os.name == "nt", "请用 CODER_API_URL 和 CODER_API_KEY 环境变量提供密钥。")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("contents", ctypes.c_void_p)]

    def blob(value):
        array = (ctypes.c_byte * len(value)).from_buffer_copy(value)
        return Blob(len(value), ctypes.cast(array, ctypes.c_void_p))

    crypt = ctypes.windll.crypt32
    call = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    out = Blob()
    ok = call(
        ctypes.byref(blob(data)),
        None,
        ctypes.byref(blob(b"coder-" + binding.encode("ascii"))),
        None,
        None,
        1,
        ctypes.byref(out),
    )
    require(ok, "当前 Windows 账户无法读取密钥，请在模型设置中重新输入。")
    try:
        return ctypes.string_at(out.contents, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.contents))


@dataclass(frozen=True)
class Profile:
    base: str
    model: str
    name: str
    context: int = 8192
    input_limit: int = 6144
    output_limit: int = 1536
    body: dict = field(default_factory=dict, repr=False)
    variants: dict = field(default_factory=dict, repr=False)
    identity: tuple[str, ...] = field(default_factory=tuple, repr=False)
    sealed: str = field(default="", repr=False)
    health: str = ""
    launcher: str = field(default="", repr=False)
    existing: bool = False
    use_outline: bool = False
    structured: bool = False

    @property
    def binding(self):
        return digest(self.base + "\n" + self.model)[:24]

    @property
    def trusted_local(self):
        return self.existing and urlsplit(self.base).hostname in LOOPBACK

    @property
    def modes(self) -> dict:
        return {k: v for k, v in MODES.items() if k == "default" or k in self.variants}

    def key(self) -> str:
        if self.identity:
            require(self.trusted_local, "本机身份仅用于原有的本机推理连接。")
            token = run_local(self.identity, message="本机模型身份验证失败，请检查已有连接。").strip()
            require(0 < len(token) < 8192 and token.isascii(), "本机模型授权不可用。")
            value = token.decode("ascii")
        elif self.sealed:
            try:
                value = _protect(
                    base64.b64decode(self.sealed, validate=True), self.binding, False
                ).decode()
            except (UnicodeError, ValueError):
                raise CoderError("密钥格式错误，请重新配置连接。") from None
        elif (
            os.environ.get("CODER_API_URL", "").rstrip("/").removesuffix("/chat/completions")
            == self.base
        ):
            value = os.environ.get("CODER_API_KEY", "")
        else:
            value = _session_keys.get((home(), self.binding), "")
        require(value.isascii() and all(32 < ord(c) < 127 for c in value), "模型密钥格式无效。")
        return value

    def request(self, messages: list, mode: str, stream=True) -> dict:
        require(mode in self.modes, "当前模型没有该推理档位。")
        body = self.body | self.variants.get(mode, {})
        allowed = (
            "temperature",
            "top_p",
            "reasoning_effort",
            "reasoning_budget_tokens",
            "chat_template_kwargs",
        )
        max_tokens = min(self.output_limit, int(body.get("max_tokens", self.output_limit)))
        return {
            **{k: body[k] for k in allowed if k in body},
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": stream,
        }


def custom_profile(spec: dict) -> Profile:
    base = endpoint(str(spec.get("baseURL", "")))
    model = str(spec.get("model", "")).strip()
    require(re.fullmatch(r"[^\s\x00-\x1f]{1,240}", model), "请填写模型 ID。")
    try:
        context = int(spec.get("context") or 8192)
    except (TypeError, ValueError):
        raise CoderError("上下文长度应为整数。") from None
    require(2048 <= context <= 4_194_304, "请检查模型上下文长度。")
    reserve = min(context // 4, 2048)
    binding = digest(base + "\n" + model)[:24]
    return Profile(
        base,
        model,
        model,
        context,
        context - reserve,
        reserve,
        sealed=spec.get("sealed", ""),
        use_outline=spec.get("outlineFor") == binding,
        structured=spec.get("schemaFor") == binding,
    )


def existing_profile() -> Profile:
    try:
        old = settings().get("existing")
        require(old, "还没有已配置的本机模型。")
        root = Path(old["root"])
        require(root.is_absolute(), "本机模型配置路径无效。")
        cfg = read_json(root / "config/opencode/opencode.json")
        require(cfg, "找不到原有的模型配置。")
        provider_id, model_id = cfg["model"].split("/", 1)
        provider = cfg["providers"][provider_id]
        base = endpoint(provider["settings"]["baseURL"])
        model = provider["models"][model_id]
        limits = model.get("limit") or {}
        identity = cfg.get("identities", {}).get(provider.get("identity"), {})
        cmd = identity.get("command", []) if identity.get("type") == "command" else []
        require(isinstance(cmd, list) and all(isinstance(x, str) for x in cmd), "身份设置有误。")
        require(not cmd or urlsplit(base).hostname in LOOPBACK, "身份命令只允许原有本机连接。")
        return Profile(
            base,
            model_id,
            old.get("name") or model.get("name", model_id),
            int(limits.get("context", 8192)),
            int(limits.get("input", 6144)),
            int(limits.get("output", 2048)),
            model.get("body", {}),
            {v["id"]: v.get("body", {}) for v in model.get("variants", [])},
            tuple(cmd),
            health=old.get("health", ""),
            launcher=old.get("launcher", ""),
            existing=True,
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        raise CoderError("无法读取已配置的模型，请检查连接或手动填写模型地址。") from None


def connection() -> Profile | None:
    if os.environ.get("CODER_API_URL") and os.environ.get("CODER_MODEL"):
        return custom_profile(
            {
                "baseURL": os.environ["CODER_API_URL"],
                "model": os.environ["CODER_MODEL"],
                "context": os.environ.get("CODER_CONTEXT", "8192"),
            }
        )
    prefs = settings(True)
    if not prefs.get("kind"):
        prefs = settings()
    if prefs.get("kind") == "custom" and prefs.get("custom"):
        return custom_profile(prefs["custom"])
    return existing_profile() if settings().get("existing") else None


def save_custom(
    base: str, model: str, context: int, key: str = "", clear=False, *, outline=False, structured=None
) -> Profile:
    profile = custom_profile({"baseURL": base, "model": model, "context": context})
    data = {"baseURL": profile.base, "model": profile.model, "context": context}
    if outline:
        data["outlineFor"] = profile.binding
    previous = settings(True).get("custom") or settings().get("custom") or {}
    if structured or (structured is None and previous.get("schemaFor") == profile.binding):
        data["schemaFor"] = profile.binding
    if key:
        require(key.isascii() and all(32 < ord(c) < 127 for c in key), "请输入有效的模型密钥。")
        if WINDOWS_VAULT:
            data["sealed"] = base64.b64encode(_protect(key.encode(), profile.binding, True)).decode(
                "ascii"
            )
    elif (
        WINDOWS_VAULT
        and not clear
        and previous.get("baseURL") == profile.base
        and previous.get("model") == profile.model
        and previous.get("sealed")
    ):
        data["sealed"] = previous["sealed"]
    save_settings(kind="custom", custom=data)
    if not WINDOWS_VAULT:
        slot = (home(), profile.binding)
        token = key or ("" if clear else _session_keys.get(slot, ""))
        _session_keys.clear()
        if token:
            _session_keys[slot] = token
    return custom_profile(data)
