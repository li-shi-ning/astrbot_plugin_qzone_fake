"""渲染层单测：地址规整与失败处理（不访问网络）。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.render import (  # noqa: E402
    RenderResult,
    normalize_endpoint,
    render_html_direct,
    render_with_fallback,
)


def test_normalize_endpoint():
    assert normalize_endpoint("https://t2i.example.com") == "https://t2i.example.com/text2img"
    assert (
        normalize_endpoint("https://t2i.example.com/")
        == "https://t2i.example.com/text2img"
    )
    assert (
        normalize_endpoint("https://t2i.example.com/text2img")
        == "https://t2i.example.com/text2img"
    )
    assert normalize_endpoint("") == ""


def test_render_html_direct_without_endpoint_returns_error():
    # 显式给空地址会走 resolve_endpoint，这里直接传一个不存在的地址模拟失败
    result = asyncio.run(
        render_html_direct(
            "<html></html>",
            options={"type": "jpeg"},
            endpoint="http://127.0.0.1:1",
            timeout=1,
            retries=1,
        )
    )
    assert result.url == ""
    assert result.error


def test_render_with_fallback_uses_backend_when_direct_fails():
    class FakeStar:
        async def html_render(self, html, data, return_url=True, options=None):
            return "https://fallback.example.com/x.png"

    result = asyncio.run(
        render_with_fallback(
            "<html></html>",
            options={"type": "jpeg"},
            star=FakeStar(),
            endpoint="http://127.0.0.1:1",
            timeout=1,
            retries=1,
        )
    )
    assert result.url == "https://fallback.example.com/x.png"
    assert result.method == "html_render"


def test_render_result_defaults():
    result = RenderResult()
    assert result.url == ""
    assert result.elapsed == 0.0
    assert result.error == ""
