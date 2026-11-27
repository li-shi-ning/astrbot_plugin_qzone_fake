# QQ空间伪造说说（娱乐）

AstrBot 插件：用 QQ 官方机器人**实际能拿到的字段**，生成一张 QQ 空间风格的说说图片。

> ⚠️ 纯娱乐。浏览数、点赞列表、时间都是随机生成的；图片底部带娱乐提示。请勿用于冒充他人或传播不实信息。

## 安装

在 AstrBot 插件市场搜索 `astrbot_plugin_qzone_fake`，或手动克隆：

```bash
cd data/plugins
git clone https://github.com/li-shi-ning/astrbot_plugin_qzone_fake.git
```

重启 AstrBot，并在插件管理中启用本插件（需同时加入 `plugin_set` 白名单）。

要求：AstrBot >= 4.0.0，仅支持 `qq_official` / `qq_official_webhook` 平台。

## QQ 官方实际能拿到的数据

| 数据 | 来源 | 说明 |
|---|---|---|
| 群昵称 `username` | `raw_message.author.username` / `mentions[].username` | 用于说说作者名 |
| 群成员 openid | `author.member_openid` / `mentions[].id` | 唯一标识，不是真实 QQ 号 |
| 头像 | `thirdqq.qlogo.cn/qqapp/{appid}/{openid}/640` | 由 openid + appid 换取 |
| 被 @ 成员 | `raw_message.mentions` | 含 `id` 与 `username` |
| 消息图片 | `attachments` → `Image` 组件 | 作为说说配图 |
| 群标识 | `group_openid` | 仅用于兜底命名，不输出 |

**拿不到的**：真实 QQ 号、性别、年龄、所在地、真实访客、真实点赞、真实评论。这些都不会伪造展示，插件只随机生成浏览数与点赞昵称。

## 命令

```text
空间                          随机来一条说说
空间 [正文]                   用自己的昵称和头像发说说
空间 @某人 [正文]             替群友发说说
空间 @某人 [正文] 老王,牢A    末尾指定点赞名单
空间 帮助                     查看玩法
空间伪造 QQ号 名称 正文 [名单]  手动指定 QQ 号与昵称
```

### 伪造模式（指定 QQ 号）

```text
@机器人 空间伪造 123456789 小明 今天天气不错 老王,牢A
```

参数顺序：`QQ号` → `QQ名称` → `正文` → `[点赞列表]`

- `QQ号` 必须是纯数字（与「盒」指令规则一致）
- `QQ名称` 作为说说作者名显示，最长 30 字
- **头像用 QQ 号获取**：`q4.qlogo.cn/headimg_dl?dst_uin={QQ号}&spec=640`
- 正文与点赞列表都可留空
- 不需要 @ 任何人

点赞名单在伪造模式里是**按位置**解析的（最后一个词），规则：

| 末词形态 | 是否当名单 | 例子 |
|---|---|---|
| 含分隔符（多名字） | ✅ | `老王,牢A` |
| 含昵称符号且 ≤12 字 | ✅ | `游戏高手-艾米卡` |
| `赞:` / `点赞:` 前缀 | ✅ 强制 | `赞:老王` |
| 普通词汇 | ❌ 算正文 | `我今天 很开心` |

所以正文带空格时，用 `赞:` 显式指定名单最稳妥：

```text
空间伪造 2137079588 Loki 我累铜泥丸 赞:游戏高手-艾米卡
```

### 自定义点赞名单

在正文**之后**用空格隔开，最后写一个逗号/顿号分隔的名单：

```text
@机器人 空间 @某人 今天天气不错 老王,牢A,小明
```

- 支持的名单分隔符：`,` `，` `、` `/` `;` `；`
- 名单必须是**独立的最后一个词**，所以 `空间 今天买了苹果,香蕉,橘子` 不会被误判成名单
- 名单最多 20 人，单个昵称最多 20 字
- 指定名单后不再随机生成点赞，`liked` 状态固定为已点赞
- 只有名单、没有正文时不会被识别（需至少一个词作正文）

- 也可以把「空间」换成「说说」或「伪造空间」。
- 多个 @ 时取**最后一个非机器人** @；机器人自己的 @ 会被忽略。
- 带图发送时，图片会作为说说配图（默认最多 4 张）。
- 正文为空且有配图时，也可以正常生成。

> 注意：QQ 官方适配器不保证把成员 @ 解析成 `At` 组件，文本里的 `<@openid>` 同样支持。

## 输出

渲染为 PNG 图片，包含：

- 头像（openid 换取的真实群头像）与昵称
- 正文与配图
- 随机浏览数
- 随机的「觉得很赞」列表
- 底部娱乐提示

## 配置

| 配置项 | 说明 |
|---|---|
| `qzone_settings.max_text_len` | 正文最大长度，默认 300 |
| `qzone_settings.max_photos` | 配图最大数量，默认 4 |
| `qzone_settings.enable_disclaimer` | 是否显示娱乐提示 |
| `qzone_settings.max_photo_bytes` | 单张配图原始大小上限 |
| `qzone_settings.max_photo_data_uri_bytes` | 压缩后配图上限 |
| `qzone_settings.max_photo_dimension` | 配图最长边 |
| `qzone_settings.enable_custom_likers` | 允许末尾自定义点赞名单 |
| `qzone_settings.render_timeout` | 图片渲染超时（秒），默认 20 |

## 性能说明

插件默认**直连 t2i 服务**渲染，而不走 `Star.html_render`——后者会先做 Shiki
语法高亮注入（处理 1.2MB JS），对纯 HTML 卡片完全没有必要。实测同一模板：

| 方式 | 耗时 |
|---|---|
| `Star.html_render` | 5.2 s |
| 直连 t2i `POST /generate` | 1.0 ~ 1.6 s |

QQ 官方被动回复窗口很短，5 秒以上经常超时，表现为「生成失败」。

## 支持平台

- `qq_official`
- `qq_official_webhook`

## 许可

AGPL-3.0
