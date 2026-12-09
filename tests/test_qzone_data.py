"""空间伪造插件的数据归一化单测（不依赖 AstrBot 运行环境）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.qzone_data import (  # noqa: E402
    MAX_COMMENT_LEN,
    build_avatar_url,
    collect_self_ids,
    extract_photo_urls,
    fallback_display_name,
    is_numeric_qq,
    is_valid_target_id,
    parse_fabrication_args,
    resolve_author,
    parse_post_sections,
    random_comments,
    split_comments,
    split_custom_likers,
    split_target_and_text,
)


BOT_ID = "CE2247605113DAB18BF6E2D404B4289D"
TARGET = "1A82FF6DA641D72E68D775747F608F84"
SENDER = "573C1735E901CA6E70C7F2C925327866"


class FakeComp:
    def __init__(self, *args, **kwargs):
        if args:
            self.__dict__["file"] = args[0]
        self.__dict__.update(kwargs)


class At(FakeComp):
    pass


class Plain(FakeComp):
    pass


class Image(FakeComp):
    pass


class Raw:
    def __init__(self, mentions=None):
        self.mentions = mentions or []


class MsgObj:
    self_id = BOT_ID

    def __init__(self, raw):
        self.raw_message = raw


class Platform:
    config = {"appid": "1904911996"}


class Bot:
    platform = Platform()


class FakeEvent:
    def __init__(self, chain, text, mentions=None, sender_name="四", sender_id=SENDER):
        self._chain = chain
        self._text = text
        self.message_obj = MsgObj(Raw(mentions))
        self.bot = Bot()
        self._sender_name = sender_name
        self._sender_id = sender_id

    def get_platform_name(self):
        return "qq_official"

    def get_messages(self):
        return self._chain

    def get_message_str(self):
        return self._text

    def get_self_id(self):
        return BOT_ID

    def get_sender_id(self):
        return self._sender_id

    def get_sender_name(self):
        return self._sender_name

    def get_group_id(self):
        return "GROUP1"


def test_is_valid_target_id():
    assert is_valid_target_id(TARGET)
    assert is_valid_target_id("123456789")
    assert not is_valid_target_id("")
    assert not is_valid_target_id("ab")
    assert not is_valid_target_id("<@abc>")


def test_is_numeric_qq():
    assert is_numeric_qq("123456789")
    assert not is_numeric_qq(TARGET)


def test_build_avatar_url_for_openid_uses_thirdqq():
    url = build_avatar_url(TARGET, appid="1904911996")
    assert url == f"https://thirdqq.qlogo.cn/qqapp/1904911996/{TARGET}/640"


def test_build_avatar_url_for_qq_uses_qlogo():
    url = build_avatar_url("123456789")
    assert url == "https://q4.qlogo.cn/headimg_dl?dst_uin=123456789&spec=640"


def test_build_avatar_url_prefers_explicit():
    url = build_avatar_url(TARGET, appid="1", explicit_url="https://x/y.jpg")
    assert url == "https://x/y.jpg"


def test_build_avatar_url_without_appid_returns_empty():
    assert build_avatar_url(TARGET) == ""


def test_fallback_display_name_is_stable_and_hides_openid():
    first = fallback_display_name("GROUP1", TARGET)
    second = fallback_display_name("GROUP1", TARGET)
    assert first == second
    assert first.startswith("群友-")
    assert TARGET not in first


def test_collect_self_ids_includes_marker_and_self_id():
    event = FakeEvent([], "")
    ids = collect_self_ids(event)
    assert "qq_official" in ids
    assert BOT_ID in ids


def test_resolve_author_uses_mention_nickname_and_avatar():
    event = FakeEvent(
        [At(qq=BOT_ID), Plain(f"空间 <@{TARGET}> 今天天气不错")],
        f"空间 <@{TARGET}> 今天天气不错",
        mentions=[
            {"id": BOT_ID, "username": "梅露露", "is_you": True},
            {"id": TARGET, "username": "夕拾", "is_you": False},
        ],
    )
    author = resolve_author(event, target_id=TARGET)
    assert author.name == "夕拾"
    assert author.user_id == TARGET
    assert author.avatar_url == (
        f"https://thirdqq.qlogo.cn/qqapp/1904911996/{TARGET}/640"
    )


def test_resolve_author_falls_back_to_sender():
    event = FakeEvent([At(qq=BOT_ID), Plain("空间 你好")], "空间 你好")
    author = resolve_author(event)
    assert author.user_id == SENDER
    assert author.name == "四"


def test_extract_photo_urls():
    event = FakeEvent(
        [
            At(qq=BOT_ID),
            Plain("空间"),
            Image(url="https://cdn.example.com/a.jpg"),
            Image(file="https://cdn.example.com/b.jpg"),
            Image(file="base64://abc"),
        ],
        "空间",
    )
    assert extract_photo_urls(event) == [
        "https://cdn.example.com/a.jpg",
        "https://cdn.example.com/b.jpg",
        "base64://abc",
    ]


def test_extract_photo_urls_supports_local_paths():
    event = FakeEvent(
        [
            At(qq=BOT_ID),
            Plain("空间"),
            Image(file="/AstrBot/data/temp/a.png"),
            Image(file="file:///AstrBot/data/temp/b.jpg"),
        ],
        "空间",
    )
    assert extract_photo_urls(event) == [
        "file:///AstrBot/data/temp/a.png",
        "file:///AstrBot/data/temp/b.jpg",
    ]


def test_split_target_and_text_takes_last_non_bot_mention():
    second = "BBBBB22222AAAAA"
    text = f"空间 <@{TARGET}> <@{second}> 今天的说说"
    event = FakeEvent(
        [At(qq=BOT_ID), Plain(text)], text
    )
    target, body = split_target_and_text(event, text)
    assert target == second
    assert body == "空间 今天的说说"


def test_split_target_and_text_ignores_bot_mention():
    text = f"空间 <@{BOT_ID}> 只有机器人"
    event = FakeEvent([At(qq=BOT_ID), Plain(text)], text)
    target, body = split_target_and_text(event, text)
    assert target == ""
    assert body == "空间 只有机器人"


def test_target_from_mentions_when_at_markup_stripped():
    """QQ 官方有时会把成员的 <@openid> 一并剥掉，只能靠 mentions 兜底。"""
    text = "空间   将我的爱弃止于此"
    event = FakeEvent(
        [At(qq=BOT_ID), Plain(text)],
        text,
        mentions=[
            {"id": BOT_ID, "username": "梅露露", "is_you": True},
            {"id": TARGET, "username": "夕拾", "is_you": False},
        ],
    )
    target, body = split_target_and_text(event, text)
    assert target == TARGET
    assert body == "空间 将我的爱弃止于此"


def test_no_target_when_mentions_only_has_bot():
    """只有机器人被 @ 时不能凭空造目标。"""
    text = "空间 今天天气不错"
    event = FakeEvent(
        [At(qq=BOT_ID), Plain(text)],
        text,
        mentions=[{"id": BOT_ID, "username": "梅露露", "is_you": True}],
    )
    target, body = split_target_and_text(event, text)
    assert target == ""
    assert body == text


def test_mentions_fallback_ignores_sender_self():
    """mentions 里只有自己时不应把自己当成目标。"""
    text = "空间 自言自语"
    event = FakeEvent(
        [At(qq=BOT_ID), Plain(text)],
        text,
        mentions=[
            {"id": BOT_ID, "is_you": True},
            {"id": SENDER, "username": "四", "is_you": False},
        ],
    )
    target, _ = split_target_and_text(event, text)
    assert target == ""


def test_explicit_at_wins_over_mentions_fallback():
    """文本里有明确 @ 时以文本为准。"""
    other = "CCCCC33333DDDDD"
    text = f"空间 <@{TARGET}> 正文"
    event = FakeEvent(
        [At(qq=BOT_ID), Plain(text)],
        text,
        mentions=[
            {"id": BOT_ID, "is_you": True},
            {"id": other, "username": "别人", "is_you": False},
        ],
    )
    target, _ = split_target_and_text(event, text)
    assert target == TARGET


def test_split_custom_likers_explicit_marker():
    body, likers = split_custom_likers("我讨厌你们 赞:爱素")
    assert body == "我讨厌你们"
    assert likers == ["爱素"]


def test_split_custom_likers_marker_multiple_names():
    body, likers = split_custom_likers("正文 赞:老王,牢A")
    assert body == "正文"
    assert likers == ["老王", "牢A"]


def test_split_custom_likers_pipe_separated():
    body, likers = split_custom_likers("正文 赞:老王 | 牢A | 小明")
    assert body == "正文"
    assert likers == ["老王", "牢A", "小明"]


def test_split_custom_likers_marker_aliases():
    for marker in ("赞:", "点赞:", "likers:", "LIKER："):
        body, likers = split_custom_likers(f"正文 {marker}小明")
        assert body == "正文", marker
        assert likers == ["小明"], marker


def test_split_custom_likers_marker_only():
    body, likers = split_custom_likers("赞:爱素")
    assert body == ""
    assert likers == ["爱素"]


def test_split_custom_likers_marker_extra_spaces():
    body, likers = split_custom_likers("我讨厌你们   赞:  爱素")
    assert body == "我讨厌你们"
    assert likers == ["爱素"]


def test_split_custom_likers_without_marker_is_all_body():
    """没有 赞: 标记时，空格/逗号列举都不算名单。"""
    for text in (
        "我讨厌你们 老王,牢A",
        "今天买了苹果,香蕉,橘子",
        "我今天 很开心",
        "我讨厌你们 爱素",
    ):
        body, likers = split_custom_likers(text)
        assert likers == [], text
        assert body == text, text


def test_split_custom_likers_marker_without_names():
    body, likers = split_custom_likers("正文 赞:")
    assert likers == []
    assert body == "正文 赞:"


def test_split_custom_likers_empty_input():
    assert split_custom_likers("") == ("", [])
    assert split_custom_likers("   ")[1] == []


def test_split_custom_likers_dedupes():
    body, likers = split_custom_likers("正文 赞:甲,甲,乙")
    assert likers == ["甲", "乙"]
    assert body == "正文"


def test_split_custom_likers_marker_not_mid_word():
    """标记必须位于行首或空白之后，正文里的「点赞:」不影响。"""
    body, likers = split_custom_likers("我最喜欢点赞:这个功能")
    assert likers == []
    assert body == "我最喜欢点赞:这个功能"


def test_parse_fabrication_args_full():
    qq, name, body, likers = parse_fabrication_args(
        "123456789 小明 今天天气不错 赞:老王,牢A"
    )
    assert qq == "123456789"
    assert name == "小明"
    assert body == "今天天气不错"
    assert likers == ["老王", "牢A"]


def test_parse_fabrication_args_without_likers():
    qq, name, body, likers = parse_fabrication_args("123456789 小明 今天天气不错")
    assert (qq, name, body, likers) == ("123456789", "小明", "今天天气不错", [])


def test_parse_fabrication_args_name_only():
    qq, name, body, likers = parse_fabrication_args("123456789 小明")
    assert (qq, name, body, likers) == ("123456789", "小明", "", [])


def test_parse_fabrication_args_marker_required_for_likers():
    """伪造模式也必须用 赞: 标记，否则整段算正文。"""
    qq, name, body, likers = parse_fabrication_args(
        "2137079588 Loki 我累铜泥丸 游戏高手-艾米卡"
    )
    assert body == "我累铜泥丸 游戏高手-艾米卡"
    assert likers == []

    qq, name, body, likers = parse_fabrication_args(
        "2137079588 Loki 我累铜泥丸 赞:游戏高手-艾米卡"
    )
    assert (qq, name, body, likers) == (
        "2137079588",
        "Loki",
        "我累铜泥丸",
        ["游戏高手-艾米卡"],
    )


def test_parse_fabrication_args_keeps_spaced_body():
    """正文带空格且末词是普通词时，整段当正文。"""
    qq, name, body, likers = parse_fabrication_args("123456789 小明 我今天 很开心")
    assert body == "我今天 很开心"
    assert likers == []


def test_parse_fabrication_args_explicit_marker():
    """用「赞:」显式标记时，单个普通名字也能当名单。"""
    qq, name, body, likers = parse_fabrication_args(
        "123456789 小明 我今天 很开心 赞:老王"
    )
    assert body == "我今天 很开心"
    assert likers == ["老王"]


def test_parse_fabrication_args_explicit_marker_multi():
    qq, name, body, likers = parse_fabrication_args(
        "123456789 小明 正文 赞:老王,牢A"
    )
    assert body == "正文"
    assert likers == ["老王", "牢A"]


def test_parse_fabrication_args_rejects_non_numeric_qq():
    assert parse_fabrication_args("abc 小明 正文") is None
    assert parse_fabrication_args("123abc 小明 正文") is None


def test_parse_fabrication_args_rejects_missing_parts():
    assert parse_fabrication_args("") is None
    assert parse_fabrication_args("123456789") is None


def test_parse_fabrication_args_body_with_commas_safe():
    qq, name, body, likers = parse_fabrication_args(
        "123456789 小明 今天买了苹果,香蕉,橘子"
    )
    assert body == "今天买了苹果,香蕉,橘子"
    assert likers == []


def test_parse_fabrication_args_keeps_multiword_body():
    qq, name, body, likers = parse_fabrication_args(
        "123456789 小明 我今天 很开心 真的"
    )
    assert body == "我今天 很开心 真的"
    assert likers == []


def test_parse_fabrication_args_qq_is_digits_only():
    """与「盒」指令一致：纯数字即视为 QQ 号。"""
    qq, name, _body, _likers = parse_fabrication_args("12345 小明 x")
    assert qq == "12345"
    assert qq.isdigit()


def test_fabricated_avatar_uses_qlogo():
    url = build_avatar_url("123456789")
    assert url == "https://q4.qlogo.cn/headimg_dl?dst_uin=123456789&spec=640"


def test_split_custom_likers_explicit_marker_single_name():
    """普通模式也支持 `赞:` 前缀指定单个名字。"""
    body, likers = split_custom_likers("我讨厌你们 赞:爱素")
    assert body == "我讨厌你们"
    assert likers == ["爱素"]


def test_split_custom_likers_explicit_marker_multi_names():
    body, likers = split_custom_likers("正文 赞:老王,牢A")
    assert body == "正文"
    assert likers == ["老王", "牢A"]


def test_split_custom_likers_marker_only():
    body, likers = split_custom_likers("赞:爱素")
    assert body == ""
    assert likers == ["爱素"]


def test_split_custom_likers_marker_aliases():
    for marker in ("赞:", "点赞:", "likers:", "LIKER："):
        body, likers = split_custom_likers(f"正文 {marker}小明")
        assert body == "正文", marker
        assert likers == ["小明"], marker


def test_split_custom_likers_without_marker_keeps_single_plain_name():
    """没有 `赞:` 标记时，单个普通名字仍算正文，避免误伤。"""
    body, likers = split_custom_likers("我讨厌你们 爱素")
    assert likers == []
    assert body == "我讨厌你们 爱素"


# ────────────── 评论区 ──────────────


def test_split_comments_qq_based():
    body, comments = split_comments(
        "我讨厌你们 评:123456789 老王 太真实了 | 987654321 小明 哈哈哈哈"
    )
    assert body == "我讨厌你们"
    assert [(c.user_id, c.name, c.text) for c in comments] == [
        ("123456789", "老王", "太真实了"),
        ("987654321", "小明", "哈哈哈哈"),
    ]


def test_split_comments_at_based():
    lookup = {"AAAAA11111": "小明"}
    body, comments = split_comments("正文 评:<@AAAAA11111> 太真实了", lookup)
    assert body == "正文"
    assert (comments[0].user_id, comments[0].name, comments[0].text) == (
        "AAAAA11111",
        "小明",
        "太真实了",
    )


def test_split_comments_short_form_still_works():
    body, comments = split_comments("正文 评:小明:太真实了")
    assert body == "正文"
    assert comments[0].name == "小明"
    assert comments[0].text == "太真实了"


def test_split_comments_without_name():
    body, comments = split_comments("正文 评:太真实了")
    assert body == "正文"
    assert len(comments) == 1
    assert comments[0].name == "空间访客"
    assert comments[0].text == "太真实了"


def test_split_comments_reply_style():
    body, comments = split_comments("正文 评:小明 回复 小红:你说得对")
    assert body == "正文"
    assert len(comments) == 1
    assert comments[0].name == "小明"
    assert comments[0].reply_to == "小红"
    assert comments[0].text == "你说得对"


def test_split_comments_pipe_separator():
    body, comments = split_comments("正文 评:111111 甲 1 | 222222 乙 2")
    assert body == "正文"
    assert len(comments) == 2


def test_split_comments_no_marker():
    body, comments = split_comments("我讨厌你们")
    assert body == "我讨厌你们"
    assert comments == []


def test_split_comments_aliases():
    for marker in ("评:", "评论:", "comment:"):
        body, comments = split_comments(f"正文 {marker}小明:哈哈")
        assert body == "正文", marker
        assert comments and comments[0].name == "小明", marker


def test_comments_and_likers_together_either_order():
    for text in (
        "正文 评:111111 小明 哈哈 赞:爱素",
        "正文 赞:爱素 评:111111 小明 哈哈",
    ):
        body, likers, comments = parse_post_sections(text)
        assert body == "正文", text
        assert likers == ["爱素"], text
        assert [(c.name, c.text) for c in comments] == [("小明", "哈哈")], text


def test_split_comments_truncates_long_text():
    body, comments = split_comments("正文 评:小明:" + "啊" * 100)
    assert len(comments[0].text) <= MAX_COMMENT_LEN + 1


def test_random_comments_respects_count():
    import random

    rng = random.Random(1)
    assert len(random_comments(rng, 0)) == 0
    assert len(random_comments(rng, 2)) == 2


def test_no_random_comments_by_default():
    """没写 `评:` 时评论区应为空，不默认随机添加。"""
    body, likers, comments = parse_post_sections("我讨厌你们")
    assert body == "我讨厌你们"
    assert likers == []
    assert comments == []


def test_comments_only_when_marker_present():
    body, _likers, comments = parse_post_sections(
        "我讨厌你们 评:123456789 老王 太真实了"
    )
    assert body == "我讨厌你们"
    assert len(comments) == 1
    assert comments[0].name == "老王"
