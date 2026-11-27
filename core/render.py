"""说说图片渲染。

AstrBot 的 ``Star.html_render`` 会先做 Shiki 语法高亮注入（处理 1.2MB JS），
对「纯 HTML 卡片」这种无代码内容纯属浪费——实测同一份模板经封装要 5.2s，
直接请求 t2i 服务只要 0.54s。

QQ 官方被动回复有时间限制，因此这里默认走直连，封装仅作兜底。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

try:
    from astrbot.api import logger
except ImportError:  # 单测环境
    import logging

    logger = logging.getLogger("qzone_fake")

#: 单次渲染超时（秒）
DEFAULT_TIMEOUT = 25.0
#: 失败重试次数
DEFAULT_RETRIES = 2
#: t2i 服务默认地址（与 AstrBot 配置一致时可省略）
DEFAULT_ENDPOINT = "https://t2i.lishining.top/text2img"


@dataclass
class RenderResult:
    """渲染结果。"""

    url: str = ""
    elapsed: float = 0.0
    method: str = ""
    error: str = ""


def normalize_endpoint(endpoint: str) -> str:
    """把配置里的地址规整成 ``.../text2img`` 形式。"""
    text = str(endpoint or "").strip().rstrip("/")
    if not text:
        return ""
    if not text.endswith("text2img"):
        text += "/text2img"
    return text


def resolve_endpoint() -> str:
    """读取 AstrBot 的 t2i 配置，读不到时用默认地址。"""
    try:
        from astrbot.core.config import astrbot_config

        configured = str(astrbot_config.get("t2i_endpoint", "") or "").strip()
        if configured:
            return normalize_endpoint(configured)
    except Exception:  # noqa: BLE001
        pass
    return DEFAULT_ENDPOINT


async def render_html_direct(
    html: str,
    *,
    options: dict[str, Any],
    endpoint: str = "",
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
) -> RenderResult:
    """直接请求 t2i 服务渲染 HTML，返回图片 URL。"""
    import aiohttp

    target = normalize_endpoint(endpoint) or resolve_endpoint()
    if not target:
        return RenderResult(error="未配置 t2i 服务地址")

    payload = {
        "tmpl": html,
        "json": True,
        "tmpldata": {},
        "options": options,
    }

    last_error = ""
    for attempt in range(max(1, retries)):
        started = time.monotonic()
        try:
            client_timeout = aiohttp.ClientTimeout(total=timeout)
            async with aiohttp.ClientSession(timeout=client_timeout) as session:
                async with session.post(
                    f"{target}/generate", json=payload
                ) as resp:
                    body = await resp.read()
                    elapsed = time.monotonic() - started
                    if resp.status != 200:
                        last_error = f"HTTP {resp.status}: {body[:120]!r}"
                        logger.warning(
                            "[QzoneFake] 渲染失败（第 %s 次）: %s",
                            attempt + 1,
                            last_error,
                        )
                        continue
                    try:
                        data = await resp.json(content_type=None)
                    except Exception:  # noqa: BLE001
                        import json

                        data = json.loads(body)
                    image_id = (data.get("data") or {}).get("id")
                    if not image_id:
                        last_error = f"响应缺少 id: {body[:120]!r}"
                        continue
                    return RenderResult(
                        url=f"{target}/{image_id}",
                        elapsed=elapsed,
                        method="direct",
                    )
        except Exception as exc:  # noqa: BLE001
            elapsed = time.monotonic() - started
            last_error = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "[QzoneFake] 渲染异常（第 %s 次，%.2fs）: %s",
                attempt + 1,
                elapsed,
                last_error,
            )

    return RenderResult(error=last_error or "未知错误")


async def render_with_fallback(
    html: str,
    *,
    options: dict[str, Any],
    star: Any = None,
    endpoint: str = "",
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
) -> RenderResult:
    """优先直连渲染；失败时退回 AstrBot 的 ``html_render``。"""
    result = await render_html_direct(
        html,
        options=options,
        endpoint=endpoint,
        timeout=timeout,
        retries=retries,
    )
    if result.url:
        logger.info(
            "[QzoneFake] 渲染完成：%s，耗时 %.2fs", result.method, result.elapsed
        )
        return result

    html_render = getattr(star, "html_render", None) if star is not None else None
    if not callable(html_render):
        return result

    logger.warning("[QzoneFake] 直连渲染失败，回退到 html_render：%s", result.error)
    started = time.monotonic()
    try:
        url = await html_render(html, {}, return_url=True, options=options)
        return RenderResult(
            url=str(url or ""),
            elapsed=time.monotonic() - started,
            method="html_render",
        )
    except Exception as exc:  # noqa: BLE001
        return RenderResult(
            error=f"{result.error}；回退也失败：{type(exc).__name__}: {exc}",
            elapsed=time.monotonic() - started,
            method="html_render",
        )
