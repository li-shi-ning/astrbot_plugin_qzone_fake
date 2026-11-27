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
class QzonePost:
    """一条待渲染的说说。"""

    author: QzoneAuthor
    text: str = ""
    photos: list[str] = field(default_factory=list)
    views: int = 1
    liked: bool = False
    likers: list[str] = field(default_factory=list)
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
#: 单个点赞昵称的最大长度
MAX_LIKER_NAME_LEN = 20


def split_custom_likers(text: str) -> tuple[str, list[str]]:
    """从正文里拆出点赞名单。

    **只认 ``赞:`` 前缀**（也接受 ``点赞:`` / ``likers:`` 作为别名）。
    出现标记后，标记之后的所有内容都视为点赞名单，标记之前的内容是正文::

        空间 @某人 我讨厌你们 赞:爱素
        → 正文「我讨厌你们」，名单「爱素」

        空间 @某人 赞:老王,牢A 今天很开心
        → 正文「今天很开心」，名单「老王、牢A」

    没有 ``赞:`` 标记时，整段都是正文——正文里的空格和逗号列举
    （例如 ``今天买了苹果,香蕉,橘子``）不会被误判成名单。

    Returns:
        (正文, 名单列表)。没有标记时名单为空、正文原样返回。
    """
    original = str(text or "")
    if not original.strip():
        return original, []

    # 找到第一个名单标记的位置
    match = _LIKER_MARKER_SEARCH_RE.search(original)
    if not match:
        return original, []

    body = original[: match.start()]
    liker_part = original[match.end() :]
    likers = parse_liker_token(liker_part)
    if not likers:
        # 标记后没有合法名字：整体按正文处理，避免吞掉内容
        return original, []

    # 正文可能因移除标记留下多余空白，压成单行间隔
    body = re.sub(r"[ \t]+", " ", body).strip()
    return body, likers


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
    body, likers = split_custom_likers(rest)
    return qq, name, body, likers


def parse_liker_token(token: str) -> list[str]:
    """解析一个点赞名单词，允许只有单个名字。

    与 :func:`split_custom_likers` 的区别：这里不要求至少两个名字，
    因为调用方已经通过位置（最后一个参数）确定了它就是名单。
    """
    raw = str(token or "").strip()
    if not raw:
        return []

    raw = _LIKER_MARKER_RE.sub("", raw)
    parts = [item.strip() for item in _LIKER_SEP_RE.split(raw)]
    parts = [item for item in parts if item]

    # 名字里可能混入空格（如「牢A 今天很开心」），按空白再切一次，
    # 避免把整句当成一个昵称。
    expanded: list[str] = []
    for name in parts:
        for piece in name.split():
            if piece and piece not in expanded:
                expanded.append(piece)

    cleaned: list[str] = []
    for name in expanded:
        if len(name) > MAX_LIKER_NAME_LEN:
            return []
        if name[0] in "-—+=":
            return []
        if name not in cleaned:
            cleaned.append(name)
    return cleaned[:MAX_CUSTOM_LIKERS]
