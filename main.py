"""QQ 空间伪造说说（娱乐向）。

基于 QQ 官方机器人能拿到的真实字段（群昵称、openid 头像、@ 成员、
消息图片）生成一张「像空间说说」的图片，其余浏览数、点赞等均为随机值。

显式标注为娱乐用途，输出图片底部带有提示文字。
"""

from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

import astrbot.api.message_components as Comp
from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register
from astrbot.core.config import AstrBotConfig

try:
    from .core.media import fetch_photo_data_uris
    from .core.qzone_data import (
        QzoneAuthor,
        QzonePost,
        build_avatar_url,
        build_mention_lookup,
        extract_photo_urls,
        fill_comment_avatars,
        parse_fabrication_args,
        parse_post_sections,
        random_comments,
        resolve_appid,
        resolve_author,
        split_target_and_text,
    )
    from .core.render import render_with_fallback
except ImportError:
    import sys

    plugin_dir = Path(__file__).resolve().parent
    if str(plugin_dir) not in sys.path:
        sys.path.insert(0, str(plugin_dir))
    from core.media import fetch_photo_data_uris
    from core.qzone_data import (
        QzoneAuthor,
        QzonePost,
        build_avatar_url,
        build_mention_lookup,
        extract_photo_urls,
        fill_comment_avatars,
        parse_fabrication_args,
        parse_post_sections,
        random_comments,
        resolve_appid,
        resolve_author,
        split_target_and_text,
    )
    from core.render import render_with_fallback

PLUGIN_NAME = "astrbot_plugin_qzone_fake"
QQOFFICIAL_PLATFORMS = {"qq_official", "qq_official_webhook"}
BOT_AT_MARKER = "qq_official"

COMMAND_PREFIXES = ("空间伪造", "空间", "说说")
#: 伪造模式前缀（需要 QQ号 + 名称，不需要 @）
FABRICATION_PREFIX = "空间伪造"
HELP_ALIASES = ("帮助", "help", "?", "？")
MAX_TEXT_LEN = 300
MAX_PHOTOS = 4
#: 配图处理上限（可在配置里覆盖）
DEFAULT_MAX_PHOTO_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_PHOTO_DATA_URI_BYTES = 1_500_000
DEFAULT_MAX_PHOTO_DIMENSION = 1200
#: 画布宽度（手机竖屏观感），高度由 t2i 按内容自动裁剪
CANVAS_WIDTH = 820

DEFAULT_TEXTS = [
    "今天也是元气满满的一天！",
    "突然想发条说说，但又不知道说什么。",
    "夜深了，emo 一下。",
    "记录一下今天的小确幸。",
    "有人一起打游戏吗？",
]

LIKER_POOL = [
    "一只小可爱",
    "路过的风",
    "深夜不睡的人",
    "隔壁老王",
    "打工人本人",
    "海边的卡夫卡",
    "今天也要努力",
    "懒得取名字",
]


def _build_button(button_id: str, label: str, data: str) -> dict[str, Any]:
    return {
        "id": button_id,
        "render_data": {
            "label": label,
            "visited_label": label,
            "style": 1,
        },
        "action": {
            "type": 2,
            "permission": {"type": 2},
            "data": data,
            "reply": True,
            "enter": False,
            "unsupport_tips": "当前客户端不支持该按钮。",
        },
    }


def _build_help_keyboard() -> dict[str, Any]:
    return {
        "content": {
            "rows": [
                {
                    "buttons": [
                        _build_button("qzone_random", "随机说说", "空间"),
                        _build_button("qzone_help", "玩法帮助", "空间 帮助"),
                    ]
                },
                {
                    "buttons": [
                        _build_button("qzone_write", "写点什么", "空间 [正文]"),
                    ]
                },
            ]
        }
    }


def _format_help_text() -> str:
    return (
        "QQ 空间伪造（娱乐）\n"
        "空间 [正文]               用自己的昵称和头像发说说\n"
        "空间 @某人 [正文]         替群友发说说（取最后一个被 @ 的人）\n"
        "空间 @某人 正文 老王,牢A  末尾可指定点赞名单（逗号/顿号分隔）\n"
        "空间伪造 QQ号 名称 正文 [名单]  手动指定 QQ 号和昵称（头像用 QQ 号）\n"
        "  名单只认 赞: 前缀，例：赞:老王,牢A\n"
        "评论：正文 评:小明:太真实了;小红:哈哈哈哈\n"
        "      回复样式：评:小明 回复 小红:你说得对\n"
        "空间                       随机来一条\n"
        "空间 帮助                  查看玩法\n"
        "带图发送可把图片作为说说配图（最多 4 张）。\n"
        "提示：所有浏览、点赞、评论数据均为随机生成，仅用于娱乐。"
    )


def _format_page_post(
    markdown_text: str,
    keyboard: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "msg_type": 2,
        "markdown": {"content": markdown_text},
        "keyboard": keyboard,
    }


@register(
    PLUGIN_NAME,
    "lishining,Codex",
    "QQ 空间伪造说说（娱乐向），基于 QQ 官方可获取的资料生成空间风格图片",
    "v0.1.0",
)
class QzoneFakePlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config or {}
        self.template_dir = Path(__file__).resolve().parent / "templates"
        self.env = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            autoescape=select_autoescape(["html", "xml"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.rng = random.Random()
        self._data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))

    async def initialize(self):
        self._data_dir.mkdir(parents=True, exist_ok=True)

    # ───────────────────────── 指令入口 ─────────────────────────
    @filter.platform_adapter_type(
        filter.PlatformAdapterType.QQOFFICIAL
        | filter.PlatformAdapterType.QQOFFICIAL_WEBHOOK
    )
    @filter.event_message_type(filter.EventMessageType.GROUP_MESSAGE)
    @filter.command("空间", alias={"说说", "空间伪造"})
    async def qzone_command(self, event: AstrMessageEvent):
        async for result in self._handle_qzone(event):
            yield result

    async def _handle_qzone(self, event: AstrMessageEvent):
        command_text = self._extract_command_text(event)
        if command_text is None:
            return

        remainder = self._strip_prefix(command_text)
        if remainder.strip() in HELP_ALIASES:
            async for item in self._yield_payload(
                event,
                _format_page_post(_format_help_text(), _build_help_keyboard()),
            ):
                yield item
            event.stop_event()
            return

        # command_text 含前缀；remainder 已去掉前缀，因此这里判断原始文本
        fabricate = command_text.lstrip().startswith(FABRICATION_PREFIX)
        fabricated: tuple[str, str, str, list[str]] | None = None

        mention_lookup = build_mention_lookup(event)
        custom_likers: list[str] = []
        comments: list[Any] = []

        if fabricate:
            # 伪造模式：空间伪造 <QQ号> <名称> <正文> 赞:... 评:...
            fabricated = parse_fabrication_args(remainder)
            if fabricated is None:
                yield event.plain_result(
                    "格式错误，请使用：空间伪造 <QQ号> <QQ名称> <正文>"
                    " [赞:名称1 | 名称2] [评:<QQ号|@成员> [名称] 内容 | ...]\n"
                    "例：空间伪造 123456789 小明 今天天气不错 赞:老王 | 牢A"
                )
                event.stop_event()
                return
            _qq, _name, body, custom_likers = fabricated
            target_id = ""
            # 伪造模式的正文里可能还含 评: 段（parse_fabrication_args 只处理了 赞:）
            body, section_likers, comments = parse_post_sections(
                body, mention_lookup
            )
            if section_likers and not custom_likers:
                custom_likers = section_likers
        else:
            # 关键：先切出 赞:/评: 段落，避免评论里的 @成员 被当成说说目标
            remainder, section_likers, comments = parse_post_sections(
                remainder, mention_lookup
            )
            remainder = self._strip_prefix(remainder)
            target_id, body = split_target_and_text(event, remainder)
            body = self._strip_prefix(body)
            if section_likers:
                custom_likers = section_likers

        if not self._config_bool("enable_custom_likers", True):
            custom_likers = []
        if not self._config_bool("enable_custom_comments", True):
            comments = []
        elif not comments and self._config_bool("random_comments_when_empty", False):
            comments = random_comments(self.rng, self._config_int("random_comment_count", 2))

        # 评论头像：QQ 号走 qlogo，openid 用 appid 换 thirdqq 头像
        if comments:
            fill_comment_avatars(comments, resolve_appid(event))

        max_text_len = self._config_int("max_text_len", MAX_TEXT_LEN)
        max_photos = self._config_int("max_photos", MAX_PHOTOS)
        if len(body) > max_text_len:
            body = body[:max_text_len] + "…"

        raw_photo_urls = extract_photo_urls(event)[:max_photos]
        # 关键链路日志：没有配图时也能确认到底是「消息里没有图」还是
        # 「下载/压缩被跳过」，便于排查。
        logger.info(
            "[QzoneFake] 配图候选 %s 个: %s",
            len(raw_photo_urls),
            [_log_url(u) for u in raw_photo_urls],
        )
        # 远端渲染服务访问不到 QQ 图片 CDN，必须先在容器内下载并内嵌。
        photos = await fetch_photo_data_uris(
            raw_photo_urls,
            max_count=max_photos,
            max_bytes=self._config_int("max_photo_bytes", DEFAULT_MAX_PHOTO_BYTES),
            max_data_uri_bytes=self._config_int(
                "max_photo_data_uri_bytes", DEFAULT_MAX_PHOTO_DATA_URI_BYTES
            ),
            max_dimension=self._config_int(
                "max_photo_dimension", DEFAULT_MAX_PHOTO_DIMENSION
            ),
        )
        if raw_photo_urls and not photos:
            logger.warning(
                "[QzoneFake] %s 张配图全部跳过了（过大或下载失败）",
                len(raw_photo_urls),
            )
        if not body and not photos and not custom_likers:
            body = self.rng.choice(DEFAULT_TEXTS)

        try:
            post = self._build_post(
                event,
                target_id=target_id,
                text=body,
                photos=photos,
                custom_likers=custom_likers,
                comments=comments,
                fabricated=fabricated,
            )
            image_url = await self._render_post_image(post)
        except Exception as exc:  # noqa: BLE001
            logger.exception("[QzoneFake] 生成说说图片失败: %s", exc)
            yield event.plain_result(f"生成失败：{exc}")
            event.stop_event()
            return

        chain = [Comp.Image.fromURL(image_url)]
        yield event.chain_result(chain)
        event.stop_event()

    # ───────────────────────── 数据组装 ─────────────────────────
    def _build_post(
        self,
        event: AstrMessageEvent,
        *,
        target_id: str,
        text: str,
        photos: list[str],
        custom_likers: list[str] | None = None,
        comments: list[Any] | None = None,
        fabricated: tuple[str, str, str, list[str]] | None = None,
    ) -> QzonePost:
        if fabricated:
            # 伪造模式：QQ 号 + 指定名称，头像与「盒」插件一致走 qlogo
            qq, name, _body, _likers = fabricated
            author = QzoneAuthor(
                user_id=qq,
                name=name,
                avatar_url=build_avatar_url(qq),
            )
        else:
            author = resolve_author(event, target_id=target_id)

        views = self.rng.randint(8, 999)
        custom_likers = list(custom_likers or [])
        if custom_likers:
            # 用户显式给了点赞名单：以名单为准，不再随机
            liked = True
            likers = custom_likers
        else:
            liked = self.rng.random() < 0.75
            liker_count = self.rng.randint(1, 5) if liked else 0
            likers = self.rng.sample(LIKER_POOL, liker_count) if liker_count else []

        disclaimer = ""
        if self._config_bool("enable_disclaimer", True):
            disclaimer = (
                "本说说由机器人生成，账号资料来自群内公开信息，"
                "浏览与点赞均为随机数据，仅供娱乐。"
            )

        return QzonePost(
            author=author,
            text=text,
            photos=list(photos),
            views=views,
            liked=liked,
            likers=likers,
            comments=list(comments or []),
            time_text=_format_relative_time(self.rng),
            disclaimer=disclaimer,
        )

    def _config_section(self) -> dict[str, Any]:
        section = getattr(self, "config", None)
        if not isinstance(section, dict):
            return {}
        raw = section.get("qzone_settings", {})
        return raw if isinstance(raw, dict) else {}

    def _config_int(self, key: str, default: int) -> int:
        try:
            value = int(self._config_section().get(key, default))
        except (TypeError, ValueError):
            return default
        return max(1, value)

    def _config_bool(self, key: str, default: bool) -> bool:
        value = self._config_section().get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on", "是"}
        return bool(value)

    async def _render_post_image(self, post: QzonePost) -> str:
        likers_text = ""
        if post.likers:
            if len(post.likers) == 1:
                likers_text = f"{post.likers[0]}觉得很赞"
            else:
                likers_text = (
                    f"{'、'.join(post.likers)} 等 {len(post.likers)} 人觉得很赞"
                )

        html = self.env.get_template("qzone_post.html").render(
            author_name=post.author.name,
            author_initial=post.author.initial,
            author_avatar=post.author.avatar_url,
            post_text=post.text,
            photos=post.photos,
            views=post.views,
            liked=post.liked,
            likes_text=likers_text,
            comments=post.comments,
            time_text=post.time_text,
            disclaimer=post.disclaimer,
        )
        # 画布尺寸由 t2i 服务的 viewport 决定；配合 full_page 自动裁到内容高度，
        # 避免出现大片空白。JPEG + 适中质量比 PNG 更快，肉眼几乎无差异。
        options = {
            "type": "jpeg",
            "quality": 88,
            "full_page": True,
            "viewport_width": CANVAS_WIDTH,
            "viewport_height": 400,
            "device_scale_factor_level": "normal",
        }
        # 直连 t2i 服务：比 Star.html_render 快约 10 倍（后者会做 Shiki 注入）。
        result = await render_with_fallback(
            html,
            options=options,
            star=self,
            timeout=self._config_int("render_timeout", 20),
        )
        if not result.url:
            raise RuntimeError(f"图片渲染失败：{result.error}")
        return result.url

    # ───────────────────────── 指令解析 ─────────────────────────
    def _extract_command_text(self, event: AstrMessageEvent) -> str | None:
        if event.get_platform_name() not in QQOFFICIAL_PLATFORMS:
            return None
        text = (event.get_message_str() or "").strip()
        if not text:
            return None
        for prefix in COMMAND_PREFIXES:
            if text == prefix or text.startswith(prefix + " ") or text.startswith(
                prefix + "\u3000"
            ):
                return text
        return None

    @staticmethod
    def _strip_prefix(
        command_text: str,
        *,
        prefixes: tuple[str, ...] | None = None,
    ) -> str:
        text = str(command_text or "").strip()
        candidates = prefixes or COMMAND_PREFIXES
        for prefix in sorted(candidates, key=len, reverse=True):
            if text == prefix:
                return ""
            # 前缀后必须是空白，避免「空间」误吃「空间伪造」
            if text.startswith(prefix) and text[len(prefix) :][:1].isspace():
                return text[len(prefix) :].strip()
        return text

    async def _yield_payload(self, event: AstrMessageEvent, payload: dict[str, Any]):
        """优先用 QQ 官方 Markdown 按钮发送，失败时回退纯文本。"""
        group_openid = self._extract_group_openid(event)
        bot = getattr(event, "bot", None)
        api = getattr(bot, "api", None)
        if group_openid and api is not None and hasattr(api, "post_group_message"):
            try:
                await api.post_group_message(group_openid=group_openid, **payload)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("[QzoneFake] 发送按钮消息失败，回退文本: %s", exc)
        yield event.plain_result(str(payload.get("markdown", {}).get("content", "")))

    @staticmethod
    def _extract_group_openid(event: AstrMessageEvent) -> str:
        getter = getattr(event, "get_group_id", None)
        if callable(getter):
            try:
                return str(getter() or "").strip()
            except Exception:  # noqa: BLE001
                return ""
        return ""

    async def terminate(self):
        return None


def _log_url(url: str) -> str:
    """日志里只显示图片地址前缀，避免泄露带签名的完整 URL。"""
    text = str(url or "")
    if text.startswith("data:"):
        return "data:..."
    if text.startswith("file://"):
        return text[:80]
    return text.split("?")[0][:80]


def _format_relative_time(rng: random.Random) -> str:
    """生成像空间说说的时间文本。"""
    now = datetime.now()
    minutes = rng.choice([1, 3, 5, 12, 28, 45, 60, 120, 180, 300, 600, 1440])
    if minutes < 60:
        return f"{minutes}分钟前"
    if minutes < 1440:
        return f"{minutes // 60}小时前"
    if minutes < 2880:
        return "昨天 " + now.strftime("%H:%M")
    return now.strftime("%m月%d日 %H:%M")
