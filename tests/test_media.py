"""配图下载 / 压缩 / 内嵌逻辑单测（网络与 Pillow 均可控）。"""

from __future__ import annotations

import asyncio
import base64
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.media import (  # noqa: E402
    _guess_mime,
    fetch_photo_data_uris,
    load_photo,
)


def make_png(width: int = 40, height: int = 30) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), (10, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


def fake_fetch(payload: bytes, *, status_ok: bool = True):
    async def _fetch(url: str, timeout: float) -> bytes:
        if not status_ok:
            raise RuntimeError("HTTP 403")
        return payload

    return _fetch


def run(coro):
    return asyncio.run(coro)


def test_http_image_becomes_data_uri():
    png = make_png()
    result = run(
        load_photo(
            "https://multimedia.nt.qq.com.cn/download?fileid=x",
            fetch=fake_fetch(png),
        )
    )
    assert not result.skipped
    assert result.data_uri.startswith("data:image/")

    from PIL import Image

    raw = base64.b64decode(result.data_uri.split(",", 1)[1])
    with Image.open(io.BytesIO(raw)) as img:
        assert img.size == (40, 30)


def test_download_failure_is_skipped():
    result = run(
        load_photo(
            "https://example.com/a.jpg",
            fetch=fake_fetch(b"", status_ok=False),
        )
    )
    assert result.skipped
    assert "下载失败" in result.reason


def test_original_too_large_is_skipped():
    png = make_png()
    result = run(
        load_photo(
            "https://example.com/a.png",
            fetch=fake_fetch(png),
            max_bytes=10,
        )
    )
    assert result.skipped
    assert "原图过大" in result.reason


def test_compressed_still_too_large_is_skipped():
    png = make_png(600, 400)
    result = run(
        load_photo(
            "https://example.com/a.png",
            fetch=fake_fetch(png),
            max_data_uri_bytes=50,  # 强制触发「处理完仍过大」
        )
    )
    assert result.skipped
    assert "仍然过大" in result.reason


def test_large_image_is_downscaled():
    big = make_png(2000, 1500)
    result = run(
        load_photo(
            "https://example.com/big.png",
            fetch=fake_fetch(big),
            max_dimension=400,
        )
    )
    assert not result.skipped
    from PIL import Image

    raw = base64.b64decode(result.data_uri.split(",", 1)[1])
    with Image.open(io.BytesIO(raw)) as img:
        assert max(img.size) <= 400


def test_existing_data_uri_passthrough():
    png = make_png()
    uri = "data:image/png;base64," + base64.b64encode(png).decode()
    result = run(load_photo(uri))
    assert not result.skipped
    assert result.data_uri == uri


def test_oversized_data_uri_is_skipped():
    uri = "data:image/png;base64," + ("A" * 500)
    result = run(load_photo(uri, max_data_uri_bytes=100))
    assert result.skipped
    assert "data URI 过大" in result.reason


def test_base64_scheme_is_supported():
    png = make_png()
    result = run(load_photo("base64://" + base64.b64encode(png).decode()))
    assert not result.skipped
    assert result.data_uri.startswith("data:image/")


def test_unsupported_source_is_skipped():
    result = run(load_photo("ftp://example.com/a.jpg"))
    assert result.skipped
    assert "不支持" in result.reason


def test_missing_local_file_is_skipped():
    result = run(load_photo("file:///nonexistent/a.png"))
    assert result.skipped
    assert "不存在" in result.reason


def test_local_file_is_read(tmp_path):
    from PIL import Image

    path = tmp_path / "a.png"
    Image.new("RGB", (30, 20), (0, 120, 200)).save(path)
    result = run(load_photo(f"file://{path}"))
    assert not result.skipped
    assert result.data_uri.startswith("data:image/")


def test_fetch_multiple_respects_max_count():
    png = make_png()
    urls = [f"https://example.com/{i}.png" for i in range(6)]
    results = run(
        fetch_photo_data_uris(urls, max_count=2, fetch=fake_fetch(png))
    )
    assert len(results) == 2


def test_fetch_multiple_skips_failures_but_keeps_others():
    png = make_png()
    calls = {"n": 0}

    async def _fetch(url: str, timeout: float) -> bytes:
        calls["n"] += 1
        if "bad" in url:
            raise RuntimeError("HTTP 404")
        return png

    results = run(
        fetch_photo_data_uris(
            ["https://x/bad.png", "https://x/good.png"], fetch=_fetch
        )
    )
    assert len(results) == 1
    assert calls["n"] == 2


def test_guess_mime_by_header():
    assert _guess_mime(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert _guess_mime(b"GIF89a...") == "image/gif"
    assert _guess_mime(b"\xff\xd8\xff") == "image/jpeg"
