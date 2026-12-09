"""QQ 官方机器人可获取的资料 -> 空间说说数据。

QQ 官方 API 不返回真实 QQ 号，能拿到的只有：

- ``member_openid``   群成员在该机器人下的 openid（不同机器人不同）
- ``username``        群昵称 / 昵称
- ``mentions``        本条消息里被 @ 的成员（含 id 与 username）
- ``attachments``     消息图片
- 群 ``group_openid``

头像只能通过 openid 换取：

    https://thirdqq.qlogo.cn/qqapp/{appid}/{openid}/640

本模块只做数据归一化，不发送任何消息，方便单测。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: 未绑定昵称时的兜底名称前缀
FALLBACK_NAME_PREFIX = "群友-"

#: 允许出现在 openid 里的字符
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{5,64}$")

#: 数字 QQ 号
_QQ_RE = re.compile(r"^\d{5,12}$")


@dataclass
class QzoneAuthor:
    """说说作者。"""

    user_id: str
    name: str
    avatar_url: str = ""

    @property
    def initial(self) -> str:
        """头像占位字符：取名字第一个字符。"""
        for char in str(self.name or ""):
            if not char.isspace():
                return char
        return "空"


@dataclass
class QzoneComment:
    """一条评论。

    ``reply_to`` 非空时渲染成「A 回复 B：内容」的形式。
    """

    name: str
    text: str
    reply_to: str = ""
    user_id: str = ""
    avatar_url: str = ""

    @property
    def initial(self) -> str:
        """头像占位字符。"""
        for char in str(self.name or ""):
            if not char.isspace():
                return char
        return "访"


@dataclass
class QzonePost:
    """一条待渲染的说说。"""

    author: QzoneAuthor
    text: str = ""
    photos: list[str] = field(default_factory=list)
    views: int = 1
    liked: bool = False
    likers: list[str] = field(default_factory=list)
    comments: list[QzoneComment] = field(default_factory=list)
    time_text: str = ""
    disclaimer: str = "本条说说的账号、头像、浏览与点赞数据仅用于娱乐，请勿当真。"


def is_valid_target_id(value: Any) -> bool:
    text = str(value or "").strip()
    return bool(_ID_RE.match(text))


def is_numeric_qq(value: Any) -> bool:
    return bool(_QQ_RE.match(str(value or "").strip()))


def build_avatar_url(
    user_id: str,
    *,
    appid: str = "",
    explicit_url: str = "",
    size: int = 640,
) -> str:
    """按 openid / QQ 号拼头像地址。

    优先级：调用方给的现成 URL > 数字 QQ 号走 qlogo > openid + appid 走 thirdqq。
    """
    explicit_url = str(explicit_url or "").strip()
    if explicit_url.startswith(("https://", "http://")):
        return explicit_url

    user_id = str(user_id or "").strip()
    if not user_id:
        return ""

    if is_numeric_qq(user_id):
        return f"https://q4.qlogo.cn/headimg_dl?dst_uin={user_id}&spec={size}"

    appid = str(appid or "").strip()
    if not appid:
        return ""
    return f"https://thirdqq.qlogo.cn/qqapp/{appid}/{user_id}/{size}"


def fallback_display_name(group_openid: str, user_id: str) -> str:
    """没有昵称时生成稳定可读的兜底名称，避免暴露 openid。"""
    digest = hashlib.sha256(
        f"{group_openid or ''}\0{user_id or ''}".encode()
    ).hexdigest()[:8]
    return f"{FALLBACK_NAME_PREFIX}{digest.upper()}"


def _mention_value(member: Any, key: str) -> str:
    if isinstance(member, dict):
        value = member.get(key)
    else:
        value = getattr(member, key, None)
    return str(value or "").strip()


def iter_mentions(event: Any) -> list[Any]:
    """取出 QQ 官方原始消息里的 mentions 列表。"""
    message_obj = getattr(event, "message_obj", None)
    raw_message = getattr(message_obj, "raw_message", None)
    raw_data = (
        raw_message
        if isinstance(raw_message, dict)
        else getattr(raw_message, "raw_data", None)
    )
    mentions = None
    if isinstance(raw_data, dict):
        mentions = raw_data.get("mentions")
    if not isinstance(mentions, (list, tuple)):
        mentions = getattr(raw_message, "mentions", None) or []
    return list(mentions) if isinstance(mentions, (list, tuple)) else []


def collect_self_ids(event: Any) -> set[str]:
    """机器人自身的各种 id，用于把「@机器人」从目标里剔除。"""
    self_ids = {"qq_official"}
    message_obj = getattr(event, "message_obj", None)
    raw_message = getattr(message_obj, "raw_message", None)

    raw_data = (
        raw_message
        if isinstance(raw_message, dict)
        else getattr(raw_message, "raw_data", None)
    )
    if isinstance(raw_data, dict):
        bot = raw_data.get("author")
        if isinstance(bot, dict) and bot.get("bot"):
            self_ids.add(str(bot.get("member_openid") or ""))
        author = raw_data.get("author")
        if isinstance(author, dict) and author.get("is_you"):
            self_ids.add(str(author.get("member_openid") or ""))

    for attr in ("self_id",):
        value = getattr(message_obj, attr, None)
        if value:
            self_ids.add(str(value))

    get_self_id = getattr(event, "get_self_id", None)
    if callable(get_self_id):
        try:
            value = get_self_id()
        except Exception:  # noqa: BLE001
            value = None
        if value:
            self_ids.add(str(value))

    return {item for item in self_ids if item}


def resolve_appid(event: Any) -> str:
    """从平台配置里读 qq 官方 appid（thirdqq 头像地址需要）。"""
    bot = getattr(event, "bot", None)
    platform = getattr(bot, "platform", None)
    for holder in (platform, bot):
        config = getattr(holder, "config", None)
        if isinstance(config, dict):
            appid = config.get("appid")
            if appid:
                return str(appid).strip()
        appid = getattr(config, "appid", None)
        if appid:
            return str(appid).strip()
    return ""


def resolve_author(
    event: Any,
    *,
    target_id: str = "",
) -> QzoneAuthor:
    """解析作者资料。

    ``target_id`` 为空时取消息发送者；否则在被 @ 的成员里查找。
    """
    appid = resolve_appid(event)
    self_ids = collect_self_ids(event)
    group_id = str(getattr(event, "get_group_id", lambda: "")() or "")
    mentions = iter_mentions(event)

    def mention_profile(user_id: str) -> tuple[str, str]:
        for member in mentions:
            member_id = (
                _mention_value(member, "member_openid")
                or _mention_value(member, "id")
                or _mention_value(member, "user_openid")
            )
            if member_id != user_id:
                continue
            name = (
                _mention_value(member, "username")
                or _mention_value(member, "nickname")
                or _mention_value(member, "card")
                or _mention_value(member, "group_card")
            )
            avatar = _mention_value(member, "avatar") or _mention_value(
                member, "avatar_url"
            )
            return name, avatar
        return "", ""

    target_id = str(target_id or "").strip()
    if target_id and target_id not in self_ids:
        name, avatar = mention_profile(target_id)
        if not name:
            sender_id = str(getattr(event, "get_sender_id", lambda: "")() or "")
            if sender_id and sender_id == target_id:
                name = _sender_name(event)
        if not name:
            name = fallback_display_name(group_id, target_id)
        return QzoneAuthor(
            user_id=target_id,
            name=name,
            avatar_url=build_avatar_url(target_id, appid=appid, explicit_url=avatar),
        )

    sender_id = str(getattr(event, "get_sender_id", lambda: "")() or "").strip()
    name, avatar = mention_profile(sender_id)
    name = name or _sender_name(event) or fallback_display_name(group_id, sender_id)
    return QzoneAuthor(
        user_id=sender_id,
        name=name,
        avatar_url=build_avatar_url(sender_id, appid=appid, explicit_url=avatar),
    )


def _sender_name(event: Any) -> str:
    getter = getattr(event, "get_sender_name", None)
    if callable(getter):
        try:
            return str(getter() or "").strip()
        except Exception:  # noqa: BLE001
            return ""
    return ""


def extract_photo_urls(event: Any) -> list[str]:
    """从消息里的图片组件取出可渲染的 URL。"""
    urls: list[str] = []
    get_messages = getattr(event, "get_messages", None)
    if not callable(get_messages):
        return urls
    try:
        components = get_messages() or []
    except Exception:  # noqa: BLE001
        return urls

    for component in components:
        if type(component).__name__ != "Image":
            continue
        # AstrBot 可能返回网络 URL，也可能已经把图片落成本地文件
        candidates = [
            getattr(component, "url", None),
            getattr(component, "file", None),
            getattr(component, "path", None),
        ]
        for raw in candidates:
            text = str(raw or "").strip()
            if not text:
                continue
            if text.startswith(("http://", "https://", "data:image/")):
                urls.append(text)
                break
            if text.startswith(("file://", "base64://")):
                urls.append(text)
                break
            # 本地绝对路径：转成 file:// 交给 media 模块读取
            if text.startswith("/") and Path(text).suffix.lower() in {
                ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"
            }:
                urls.append(f"file://{text}")
                break
    return urls


def split_target_and_text(
    event: Any,
    command_text: str,
) -> tuple[str, str]:
    """把 ``空间 @某人 正文`` 拆成 (目标 id, 正文)。

    多个 @ 时取最后一个非机器人 @；正文里会把所有 @ 标记去掉。

    目标来源按可靠性排序：

    1. 消息里的 ``At`` 组件；
    2. 文本里的 ``<@openid>`` / CQ 码；
    3. 原始消息 ``mentions`` 中**非机器人**的成员（兜底）。

    第 3 条很关键：QQ 官方适配器有时会把文本里的成员 @ 标记一并去掉，
    此时正文里已经看不到目标，只能靠 ``mentions`` 判断用户 @ 了谁。
    """
    self_ids = collect_self_ids(event)
    target = ""

    get_messages = getattr(event, "get_messages", None)
    if callable(get_messages):
        try:
            components = get_messages() or []
        except Exception:  # noqa: BLE001
            components = []
        for component in components:
            if type(component).__name__ != "At":
                continue
            qq = str(getattr(component, "qq", "") or "").strip()
            if not qq or qq in self_ids or qq.lower() == "qq_official":
                continue
            if is_valid_target_id(qq):
                target = qq

    for pattern in (
        r"<@!?([A-Za-z0-9_-]{5,64})>",
        r"\[CQ:at,qq=([A-Za-z0-9_-]{5,64})\]",
    ):
        for candidate in re.findall(pattern, str(command_text or "")):
            if candidate in self_ids:
                continue
            target = candidate

    # 兜底：文本里已经没有 @ 标记时，从 mentions 找被 @ 的成员
    if not target:
        target = _target_from_mentions(event, self_ids, command_text)

    body = str(command_text or "")
    body = re.sub(r"<@!?[A-Za-z0-9_-]{5,64}>", " ", body)
    body = re.sub(r"\[CQ:at,qq=[A-Za-z0-9_-]{5,64}\]", " ", body)
    body = re.sub(r"\s+", " ", body).strip()
    return target, body


def _target_from_mentions(
    event: Any,
    self_ids: set[str],
    command_text: str,
) -> str:
    """从原始消息 mentions 里挑出被 @ 的成员。

    只保留「不是机器人、也不是发消息本人」的成员，并且要求其昵称确实
    出现在正文附近——避免把历史 @ 或者恰好出现在 mentions 里的机器人
    误判成目标。多个候选时取最后一个。
    """
    sender_id = str(getattr(event, "get_sender_id", lambda: "")() or "").strip()
    body = str(command_text or "")

    candidates: list[str] = []
    for member in iter_mentions(event):
        if _mention_value(member, "is_you").lower() == "true":
            continue
        member_id = (
            _mention_value(member, "member_openid")
            or _mention_value(member, "id")
            or _mention_value(member, "user_openid")
        )
        if not member_id or member_id in self_ids:
            continue
        if member_id == sender_id:
            continue
        if not is_valid_target_id(member_id):
            continue
        if member_id not in candidates:
            candidates.append(member_id)

    if not candidates:
        return ""

    # 只有一个候选且正文里看不到任何 @ 痕迹时，才认为是「@ 被剥离了」
    if len(candidates) == 1:
        return candidates[0]

    # 多个候选：优先挑昵称出现在正文里的那个
    matched = ""
    for member in iter_mentions(event):
        member_id = (
            _mention_value(member, "member_openid")
            or _mention_value(member, "id")
            or _mention_value(member, "user_openid")
        )
        if member_id not in candidates:
            continue
        name = (
            _mention_value(member, "username")
            or _mention_value(member, "nickname")
            or _mention_value(member, "card")
        )
        if name and name in body:
            matched = member_id
    return matched or candidates[-1]


#: 点赞名单里名字之间的分隔符
_LIKER_SEP_RE = re.compile(r"[,，、/;；]+")

#: 名单标记本身（匹配一个完整 token 的开头）
_LIKER_MARKER_RE = re.compile(r"^(?:赞|点赞|likers?)\s*[:：]\s*", re.IGNORECASE)

#: 在整段文本中定位名单标记：必须处于行首或空白之后，避免误伤正文。
_LIKER_MARKER_SEARCH_RE = re.compile(
    r"(?:^|(?<=\s))(?:赞|点赞|likers?)\s*[:：]\s*",
    re.IGNORECASE,
)

#: 单条说说最多展示多少个自定义点赞者
MAX_CUSTOM_LIKERS = 20
#: 单条说说最多展示多少条评论
MAX_COMMENTS = 10
#: 单条评论最大长度
MAX_COMMENT_LEN = 60
#: 单个点赞昵称的最大长度
MAX_LIKER_NAME_LEN = 20


#: 伪造模式的 QQ 号格式（与 util_official 的「盒」指令一致：纯数字）
_QQ_NUMBER_RE = re.compile(r"^\d+$")

#: 伪造模式下手动指定的昵称长度上限
MAX_FABRICATED_NAME_LEN = 30


def parse_fabrication_args(
    text: str,
) -> tuple[str, str, str, list[str]] | None:
    """解析「伪造」模式的参数。

    约定写法::

        空间伪造 <QQ号> <QQ名称> <正文> 赞:<点赞列表>

    点赞名单**必须**用 ``赞:`` 标记；没有标记时后面全部是正文。
    这样带空格的正文（``我今天 很开心``）不会被误拆。

    Returns:
        ``(QQ号, 名称, 正文, 点赞名单)``；不符合格式时返回 ``None``。
    """
    raw = str(text or "").strip()
    if not raw:
        return None

    tokens = raw.split()
    if len(tokens) < 2:
        return None

    qq = tokens[0]
    if not _QQ_NUMBER_RE.match(qq):
        return None

    name = tokens[1]
    if not name or len(name) > MAX_FABRICATED_NAME_LEN:
        return None

    rest = raw.split(None, 2)[2] if len(tokens) > 2 else ""

    # 只处理 赞: 段，把 评: 段原样留在正文里交给调用方解析，
    # 否则评论会被当成名单内容吞掉。
    before_like, like_raw = split_section(rest, _LIKER_SECTION_RE)
    likers: list[str] = []
    if like_raw:
        like_part, comment_part = split_section(like_raw, _COMMENT_MARKER_RE)
        likers = parse_liker_section(like_part)
        # 保留 评: 标记本身，供上层 parse_post_sections 继续解析
        rest = (
            f"{before_like} 评:{comment_part}".strip()
            if comment_part
            else before_like.strip()
        )

    return qq, name, re.sub(r"[ \t]+", " ", rest).strip(), likers


#: 评论文段标记（行首或空白之后）
_COMMENT_MARKER_RE = re.compile(
    r"(?:^|(?<=\s))(?:评|评论|comment)\s*[:：]\s*",
    re.IGNORECASE,
)

#: 点赞名单标记
_LIKER_SECTION_RE = re.compile(
    r"(?:^|(?<=\s))(?:赞|点赞|likers?)\s*[:：]\s*",
    re.IGNORECASE,
)

#: 评论 / 名单条目之间的分隔符
_ITEM_SEP_RE = re.compile(r"\s*\|\s*")

#: 兼容旧写法：没有 | 时用逗号分隔名单
_NAME_SEP_RE = re.compile(r"[,，、/;；]+")

#: 形如 <@openid> 的 @ 标记
_AT_MARKUP_RE = re.compile(r"<@!?([A-Za-z0-9_-]{5,64})>")

#: 评论没写名字时的默认昵称
DEFAULT_COMMENT_NAME = "空间访客"

#: 未指定评论时随机使用的评论池
RANDOM_COMMENT_POOL: list[tuple[str, str]] = [
    ("一只小可爱", "太真实了哈哈哈"),
    ("路过的风", "前排围观"),
    ("深夜不睡的人", "这条说说有点东西"),
    ("隔壁老王", "赞同"),
    ("打工人本人", "抱抱你"),
]


def build_mention_lookup(event: Any) -> dict[str, str]:
    """从消息 mentions 里构建 openid -> 昵称 的映射。"""
    lookup: dict[str, str] = {}
    for member in iter_mentions(event):
        member_id = (
            _mention_value(member, "member_openid")
            or _mention_value(member, "id")
            or _mention_value(member, "user_openid")
        )
        if not member_id:
            continue
        name = (
            _mention_value(member, "username")
            or _mention_value(member, "nickname")
            or _mention_value(member, "card")
            or _mention_value(member, "group_card")
        )
        if name:
            lookup[member_id] = name
    return lookup


def split_section(text: str, pattern: re.Pattern[str]) -> tuple[str, str]:
    """把文本按标记切成 (标记之前, 标记之后)。

    找不到标记时返回 (原文, "")。
    """
    original = str(text or "")
    match = pattern.search(original)
    if not match:
        return original, ""
    before = original[: match.start()]
    after = original[match.end() :]
    return before, after


def parse_liker_section(raw: str) -> list[str]:
    """解析点赞名单段。

    格式::

        赞:名称1 | 名称2 | 名称3

    以 ``|`` 分隔；没有 ``|`` 时兼容逗号/顿号等旧写法。
    """
    text = str(raw or "").strip()
    if not text:
        return []

    segments = [item.strip() for item in _ITEM_SEP_RE.split(text)]
    segments = [item for item in segments if item]

    if len(segments) <= 1 and _NAME_SEP_RE.search(text):
        segments = [item.strip() for item in _NAME_SEP_RE.split(text)]
        segments = [item for item in segments if item]

    cleaned: list[str] = []
    for name in segments:
        if len(name) > MAX_LIKER_NAME_LEN:
            continue
        if name[0] in "-—+=":
            continue
        if name not in cleaned:
            cleaned.append(name)
    return cleaned[:MAX_CUSTOM_LIKERS]


def parse_comment_section(
    raw: str,
    mention_lookup: dict[str, str] | None = None,
) -> list[QzoneComment]:
    """解析评论区段。

    每条评论格式::

        <QQ号> <名称> <评论内容>
        <@成员> <评论内容>

    多条用 ``|`` 分隔::

        评:123456789 小明 太真实了 | <@abc123> 哈哈哈哈

    也兼容 ``名称:内容`` 的简写形式。
    """
    text = str(raw or "").strip()
    if not text:
        return []

    lookup = mention_lookup or {}
    comments: list[QzoneComment] = []

    for piece in _ITEM_SEP_RE.split(text):
        item = piece.strip()
        if not item:
            continue

        comment = _parse_single_comment(item, lookup)
        if comment is None:
            continue
        comments.append(comment)
        if len(comments) >= MAX_COMMENTS:
            break
    return comments


def _parse_single_comment(
    item: str,
    mention_lookup: dict[str, str],
) -> QzoneComment | None:
    """解析单条评论。"""
    text = item.strip()
    if not text:
        return None

    # 1) <@openid> 开头：后续全部是评论内容
    at_match = _AT_MARKUP_RE.match(text)
    if at_match:
        user_id = at_match.group(1)
        body = text[at_match.end() :].strip()
        if not body:
            return None
        name = mention_lookup.get(user_id) or fallback_comment_name(user_id)
        return QzoneComment(
            name=name,
            text=_truncate_comment(body),
            user_id=user_id,
            avatar_url=resolve_comment_avatar(user_id, mention_lookup),
        )

    tokens = text.split()
    first = tokens[0]

    # 2) QQ号 开头：第二个词是名称，其余是内容
    if first.isdigit():
        user_id = first
        name = tokens[1] if len(tokens) > 1 else user_id
        body = " ".join(tokens[2:]).strip()
        if not body:
            # 只给了 QQ 号和名称，没有内容：把名称当内容
            body = name
            name = user_id
        return QzoneComment(
            name=name,
            text=_truncate_comment(body),
            user_id=user_id,
            avatar_url=resolve_comment_avatar(user_id, mention_lookup),
        )

    # 3) 兼容「名称:内容」
    if ":" in text or "：" in text:
        sep = ":" if ":" in text else "："
        head, tail = text.split(sep, 1)
        head, tail = head.strip(), tail.strip()
        if head and tail:
            reply_to = ""
            reply_match = re.fullmatch(r"(.+?)\s*(?:回复|回)\s*(.+)", head)
            if reply_match:
                head, reply_to = reply_match.group(1).strip(), reply_match.group(2).strip()
            return QzoneComment(
                name=head,
                text=_truncate_comment(tail),
                reply_to=reply_to,
            )

    # 4) 兜底：整条当无名评论
    return QzoneComment(
        name=DEFAULT_COMMENT_NAME,
        text=_truncate_comment(text),
    )


def _truncate_comment(text: str) -> str:
    body = str(text or "").strip()
    if len(body) > MAX_COMMENT_LEN:
        return body[:MAX_COMMENT_LEN] + "…"
    return body


def resolve_comment_avatar(
    user_id: str,
    mention_lookup: dict[str, str] | None = None,
) -> str:
    """按评论者 id 生成头像地址。

    数字 QQ 号走 qlogo；openid 需要 appid 才能换 thirdqq 头像，
    由上层在渲染前补齐。
    """
    text = str(user_id or "").strip()
    if not text:
        return ""
    if text.isdigit():
        return f"https://q4.qlogo.cn/headimg_dl?dst_uin={text}&spec=100"
    return ""


def fill_comment_avatars(
    comments: list[QzoneComment],
    appid: str = "",
) -> None:
    """给缺少头像的评论补齐头像地址（openid 用 thirdqq）。"""
    appid = str(appid or "").strip()
    for comment in comments:
        if comment.avatar_url:
            continue
        uid = str(comment.user_id or "").strip()
        if not uid:
            continue
        if uid.isdigit():
            comment.avatar_url = (
                f"https://q4.qlogo.cn/headimg_dl?dst_uin={uid}&spec=100"
            )
        elif appid:
            comment.avatar_url = (
                f"https://thirdqq.qlogo.cn/qqapp/{appid}/{uid}/100"
            )


def fallback_comment_name(user_id: str) -> str:
    """没有昵称时给 @ 成员一个稳定可读的名字。"""
    digest = hashlib.sha256(str(user_id or "").encode()).hexdigest()[:6].upper()
    return f"群友-{digest}"


def random_comments(rng: Any, count: int = 2) -> list[QzoneComment]:
    """生成随机评论，用于没写评论时填充。"""
    if count <= 0:
        return []
    picked = rng.sample(RANDOM_COMMENT_POOL, min(count, len(RANDOM_COMMENT_POOL)))
    return [QzoneComment(name=name, text=text) for name, text in picked]


def parse_post_sections(
    body: str,
    mention_lookup: dict[str, str] | None = None,
) -> tuple[str, list[str], list[QzoneComment]]:
    """把正文末尾的 ``赞:`` / ``评:`` 段落拆出来。

    顺序无关，两个段落可任意先后::

        正文内容 赞:甲 | 乙 评:123456 小明 太真实了 | <@abc> 哈哈哈哈

    Returns:
        ``(正文, 点赞名单, 评论列表)``。
    """
    text = str(body or "")
    likers: list[str] = []
    comments: list[QzoneComment] = []

    # 反复切，直到没有新的段落
    for _ in range(2):
        before_like, like_raw = split_section(text, _LIKER_SECTION_RE)
        if like_raw:
            # 名单段里可能还含着 评:
            like_part, comment_part = split_section(like_raw, _COMMENT_MARKER_RE)
            if comment_part:
                likers.extend(parse_liker_section(like_part))
                comments.extend(parse_comment_section(comment_part, mention_lookup))
                text = before_like
                continue
            likers.extend(parse_liker_section(like_part))
            text = before_like
            continue

        before_comm, comm_raw = split_section(text, _COMMENT_MARKER_RE)
        if comm_raw:
            # 评论段里可能还含着 赞:
            comm_part, like_part = split_section(comm_raw, _LIKER_SECTION_RE)
            comments.extend(parse_comment_section(comm_part, mention_lookup))
            if like_part:
                likers.extend(parse_liker_section(like_part))
            text = before_comm
            continue

        break

    body_text = re.sub(r"[ \t]+", " ", text).strip()
    return body_text, likers, comments


def split_custom_likers(text: str) -> tuple[str, list[str]]:
    """兼容旧接口：只拆 ``赞:`` 段。"""
    body, likers, _comments = parse_post_sections(text)
    return body, likers


def split_comments(
    text: str,
    mention_lookup: dict[str, str] | None = None,
) -> tuple[str, list[QzoneComment]]:
    """兼容旧接口：只拆 ``评:`` 段。"""
    body, _likers, comments = parse_post_sections(text, mention_lookup)
    return body, comments
