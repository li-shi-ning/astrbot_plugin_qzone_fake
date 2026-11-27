"""说说配图的下载与内嵌。

远端 t2i 渲染服务无法访问 QQ 的图片 CDN（`multimedia.nt.qq.com.cn` 带
时效性 `rkey` 签名，且对来源有限制），所以必须在机器人容器内把图片先
下载下来，再压缩成 base64 data URI 内嵌进 HTML。

策略（按用户要求「过大就不处理」）：

1. 只接受 http(s) / data: / base64:// 三类来源。
2. 单张原始大小超过 ``max_bytes`` → 跳过。
3. 用 Pillow 等比缩放到 ``max_dimension`` 以内并转 JPEG 压缩，
   显著减小 data URI 体积；压缩失败则保留原始字节。
4. 压缩后 data URI 仍超过 ``max_data_uri_bytes`` → 跳过。
5. 任何异常都只记日志并跳过，绝不影响整条说说的生成。
"""

from __future__ import annotations

import base64
import io
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

try:
    from astrbot.api import logger
except ImportError:  # 单测环境没有 AstrBot
    import logging

    logger = logging.getLogger("qzone_fake")

#: 单张图片原始字节上限（8 MB）
DEFAULT_MAX_BYTES = 8 * 1024 * 1024
#: 压缩后 data URI 字符串长度上限（约 1.1 MB 二进制）
DEFAULT_MAX_DATA_URI_BYTES = 1_500_000
#: 压缩后的最长边（px）
DEFAULT_MAX_DIMENSION = 1200
#: 下载超时（秒）
DEFAULT_TIMEOUT = 12.0
#: JPEG 压缩质量
JPEG_QUALITY = 85

#: 允许的图片 MIME
_ALLOWED_PREFIX = "image/"


@dataclass
class PhotoResult:
    """单张配图的处理结果。"""

    data_uri: str = ""
    skipped: bool = False
    reason: str = ""


async def fetch_photo_data_uris(
    urls: list[str],
    *,
    max_count: int = 4,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_data_uri_bytes: int = DEFAULT_MAX_DATA_URI_BYTES,
    max_dimension: int = DEFAULT_MAX_DIMENSION,
    timeout: float = DEFAULT_TIMEOUT,
    fetch: Callable[[str, float], Awaitable[bytes]] | None = None,
) -> list[str]:
    """把图片地址转换成可直接内嵌的 data URI 列表。

    ``fetch`` 可注入，方便单测替换掉真实网络请求。
    """
    fetcher = fetch or _http_get
    results: list[str] = []
    for url in urls:
        if len(results) >= max_count:
            break
        outcome = await load_photo(
            url,
            max_bytes=max_bytes,
            max_data_uri_bytes=max_data_uri_bytes,
            max_dimension=max_dimension,
            timeout=timeout,
            fetch=fetcher,
        )
        if outcome.skipped:
            logger.info(
                "[QzoneFake] 跳过配图 %s：%s", _short(url), outcome.reason
            )
            continue
        results.append(outcome.data_uri)
    return results


async def load_photo(
    source: str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_data_uri_bytes: int = DEFAULT_MAX_DATA_URI_BYTES,
    max_dimension: int = DEFAULT_MAX_DIMENSION,
    timeout: float = DEFAULT_TIMEOUT,
    fetch: Callable[[str, float], Awaitable[bytes]] | None = None,
) -> PhotoResult:
    """处理单张图片，返回可内嵌的 data URI 或跳过原因。"""
    text = str(source or "").strip()
    if not text:
        return PhotoResult(skipped=True, reason="空地址")

    # 已经是 data URI：检查体积后直通
    if text.startswith("data:image/"):
        if len(text) > max_data_uri_bytes:
            return PhotoResult(
                skipped=True,
                reason=f"data URI 过大（{len(text)} 字节）",
            )
        return PhotoResult(data_uri=text)

    raw: bytes | None = None
    if text.startswith("base64://"):
        try:
            raw = base64.b64decode(text.removeprefix("base64://"))
        except Exception:  # noqa: BLE001
            return PhotoResult(skipped=True, reason="base64 解码失败")
    elif text.startswith(("http://", "https://")):
        fetcher = fetch or _http_get
        try:
            raw = await fetcher(text, timeout)
        except Exception as exc:  # noqa: BLE001
            return PhotoResult(skipped=True, reason=f"下载失败：{exc}")
    elif text.startswith("file://"):
        # AstrBot 已把图片落成本地文件
        try:
            from pathlib import Path as _Path
            from urllib.parse import unquote, urlparse

            parsed = urlparse(text)
            path = _Path(unquote(parsed.path or ""))
            if not path.is_file():
                return PhotoResult(skipped=True, reason="本地图片不存在")
            raw = path.read_bytes()
        except Exception as exc:  # noqa: BLE001
            return PhotoResult(skipped=True, reason=f"读取本地图片失败：{exc}")
    else:
        return PhotoResult(skipped=True, reason="不支持的图片地址")

    if not raw:
        return PhotoResult(skipped=True, reason="图片内容为空")
    if len(raw) > max_bytes:
        return PhotoResult(
            skipped=True, reason=f"原图过大（{len(raw) // 1024} KB）"
        )

    return _to_data_uri(
        raw,
        max_data_uri_bytes=max_data_uri_bytes,
        max_dimension=max_dimension,
    )


def _to_data_uri(
    raw: bytes,
    *,
    max_data_uri_bytes: int,
    max_dimension: int,
) -> PhotoResult:
    """把原始字节转成 data URI，必要时压缩。"""
    compressed = _compress_image(raw, max_dimension=max_dimension)
    payload, mime = compressed if compressed else (raw, _guess_mime(raw))

    data_uri = f"data:{mime};base64," + base64.b64encode(payload).decode("ascii")
    if len(data_uri) > max_data_uri_bytes:
        # 压缩过仍然太大就不再处理
        return PhotoResult(
            skipped=True,
            reason=f"处理后的图片仍然过大（{len(data_uri) // 1024} KB）",
        )
    return PhotoResult(data_uri=data_uri)


def _compress_image(
    raw: bytes,
    *,
    max_dimension: int,
) -> tuple[bytes, str] | None:
    """等比缩放并转 JPEG；失败返回 None 表示保留原图。"""
    try:
        from PIL import Image
    except ImportError:
        return None

    try:
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            wide, high = img.size
            if not wide or not high:
                return None

            # 已经足够小就没必要重编码
            if wide <= max_dimension and high <= max_dimension and len(raw) < 400_000:
                return None

            img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img
            if img.mode == "RGBA":
                canvas = Image.new("RGB", img.size, (255, 255, 255))
                canvas.paste(img, mask=img.split()[-1])
                img = canvas
            elif img.mode != "RGB":
                img = img.convert("RGB")

            scale = min(max_dimension / wide, max_dimension / high, 1.0)
            if scale < 1.0:
                img = img.resize(
                    (max(1, int(wide * scale)), max(1, int(high * scale))),
                    Image.LANCZOS,
                )

            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return buffer.getvalue(), "image/jpeg"
    except Exception as exc:  # noqa: BLE001
        logger.debug("[QzoneFake] 图片压缩失败，保留原图：%s", exc)
        return None


def _guess_mime(raw: bytes) -> str:
    """按文件头猜 MIME，猜不到按 jpeg 处理。"""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"GIF8"):
        return "image/gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith(b"BM"):
        return "image/bmp"
    return "image/jpeg"


async def _http_get(url: str, timeout: float) -> bytes:
    """下载图片，带超时与大小上限保护。"""
    import aiohttp

    client_timeout = aiohttp.ClientTimeout(total=timeout)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            content_type = str(resp.headers.get("Content-Type", "")).lower()
            if content_type and not content_type.startswith(_ALLOWED_PREFIX):
                raise RuntimeError(f"不是图片（{content_type}）")
            return await resp.read()


def _short(text: str) -> str:
    """日志里只显示地址前缀，避免泄露带签名的完整 URL。"""
    text = str(text or "")
    if text.startswith("data:"):
        return "data:image/..."
    return text[:60] + ("..." if len(text) > 60 else "")
