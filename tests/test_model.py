import asyncio
import json
import os
import threading

import httpx
import pytest

from coder import chat, model
from coder.config import Cancelled, CoderError, settings
from coder.profiles import Profile, connection, custom_profile, endpoint, save_custom


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/v1",
        "https://bad@host/path",
        "https://host/v1?key=x",
        "file:///dev/null",
        "https://bad\\@example.org",
        "http://localhost:123456",
        "ftp://host",
        "http://127.0.0.1/ x",
    ],
)
def test_endpoint_rejections(url):
    with pytest.raises(CoderError):
        endpoint(url)


def test_mask_existing_and_key_binding(monkeypatch):
    monkeypatch.setenv("CODER_API_URL", "http://127.0.0.1:9000/v1")
    monkeypatch.setenv("CODER_API_KEY", "example-token")
    p = custom_profile({"baseURL": "http://127.0.0.1:9000/v1/chat/completions", "model": "demo"})
    assert p.key() == "example-token"
    assert not custom_profile({"baseURL": "http://localhost:9000/v1", "model": "demo"}).key()
    assert not p.use_outline
    assert "example-token" not in repr(p)


def test_session_key_never_reaches_disk_and_expires_on_switch(monkeypatch):
    monkeypatch.setattr("coder.profiles.WINDOWS_VAULT", False)
    monkeypatch.setattr("coder.profiles._session_keys", {})
    url = "http://localhost:5000/v1"
    save_custom(url, "demo", 8192, "only-this-session")
    assert "only-this-session" not in str(settings(True))
    assert "sealed" not in settings(True)["custom"]
    assert connection().key() == "only-this-session"
    assert not custom_profile({"baseURL": url, "model": "other"}).key()
    assert not custom_profile({"baseURL": url + "/other", "model": "demo"}).key()
    assert save_custom(url, "demo", 4096).key() == "only-this-session"
    save_custom(url, "demo", 4096, clear=True)
    assert not connection().key()
    save_custom(url, "demo", 4096, "only-this-session")
    save_custom(url, "other", 4096)
    assert not save_custom(url, "demo", 4096).key()


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_protected_settings_bound_to_model():
    save_custom("http://localhost:5000/v1", "demo", 8192, "sample-only", outline=True)
    assert "sample-only" not in str(settings(True))
    assert connection().key() == "sample-only" and connection().use_outline
    save_custom("http://localhost:5000/v1", "demo", 8192)
    assert connection().key() == "sample-only"
    changed = settings(True)["custom"] | {"model": "different"}
    with pytest.raises(CoderError):
        custom_profile(changed).key()
    save_custom("http://localhost:5000/v1", "different", 8192)
    assert not connection().key() and not connection().use_outline


def test_streaming_ignores_reasoning_and_model_tool_calls(profile):
    seen = []

    def respond(request):
        body = json.loads(request.content)
        assert "tools" not in body and body["stream"]
        assert str(request.url) == profile.base + "/chat/completions"
        chunks = []
        for text in ("<thi", "nk>details</t", "hink>一", "个回答"):
            obj = {
                "choices": [
                    {
                        "delta": {
                            "content": text,
                            "reasoning_content": "hidden",
                            "tool_calls": [{"function": {"name": "write"}}],
                        }
                    }
                ]
            }
            chunks.append("data: " + json.dumps(obj) + "\n\n")
        return httpx.Response(200, text="".join(chunks) + "data: [DONE]\n\n")

    got = model.complete(profile, [], on_chunk=seen.append, transport=httpx.MockTransport(respond))
    assert got == "一个回答" and "".join(seen) == got


def test_json_reply(profile):
    reply = {"choices": [{"message": {"content": "回复"}}]}
    result = model.complete(
        profile, [], transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply))
    )
    assert result == "回复"


def test_no_redirects_or_error_leaks(profile):
    urls = []

    def response(request):
        urls.append(str(request.url))
        return httpx.Response(
            307, headers={"Location": "https://other.invalid/"}, text="private upstream error"
        )

    with pytest.raises(CoderError, match="307") as info:
        model.complete(profile, [], transport=httpx.MockTransport(response))
    assert len(urls) == 1 and "private" not in str(info.value)


def test_cancel_while_reading(profile):
    cancel = threading.Event()

    async def slow(request):
        cancel.set()
        await asyncio.sleep(2)
        return httpx.Response(200, json={})

    with pytest.raises(Cancelled):
        model.complete(profile, [], cancel=cancel, transport=httpx.MockTransport(slow))


def test_incomplete_stream(profile):
    chunk = 'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
    with pytest.raises(CoderError, match="断开"):
        model.complete(
            profile, [], transport=httpx.MockTransport(lambda _: httpx.Response(200, text=chunk))
        )


def test_modes_cannot_enable_tools():
    p = Profile(
        "http://localhost:8000/v1",
        "fixture",
        "demo",
        body={"temperature": 0, "tools": ["unsafe"]},
        variants={"check": {"max_tokens": 2000, "reasoning_budget_tokens": 700}},
    )
    assert list(p.modes) == ["default", "check"]
    body = p.request([], "check")
    assert body["reasoning_budget_tokens"] == 700
    assert body["max_tokens"] == 1536 and "tools" not in body


def test_context_budget(profile):
    with pytest.raises(CoderError, match="预算"):
        chat.messages(profile, "中" * 9000, chat.Context(), [])
