# 数据来源、凭证与留存

## 平台清单

| 平台 | 模式 | 访问方式 | 认证 | 费用 | 能取到 | 取不到 | 规则与风险 |
|---|---|---|---|---|---|---|---|
| Steam | 自动采集 | 官方 Web API：`IUserReviewsService/GetAppReviews`、`ISteamNews/GetNewsForApp`；应用详情接口在官方主机上但没有文档 | 无需 Key | 免费 | 用户评价（原文、语言、是否推荐、写作时的游戏时长、有用票数、时间戳、开发者回复）；官方新闻与更新说明 | 评价下方的评论；社区讨论帖 | 匿名调用共享较低速率，超限返回 HTTP 429。评价的原始链接是 Valve 的固定格式，含作者的公开档案编号；工具不单独保存作者编号 |
| YouTube | 自动采集 | 官方 Data API v3：`search.list`、`videos.list`、`commentThreads.list`、`comments.list` | API Key | 免费额度 | 视频标题与简介、播放和评论计数、评论线程与全部回复（含父子关系） | 视频内容与字幕 | 搜索每天 100 次。非授权数据存储不超过 30 天，须刷新或删除。不得与任何抓取途径混用 |
| 其乐 | 可选，默认关闭 | 匿名公开网页，明确直连（不使用环境或系统代理）：Discuz! 版块页与帖子页 | 无（不登录、不带 Cookie） | 免费 | 版块主题列表；帖子的楼主层（当前主题的楼层回复由页面脚本加载，静态页面不含，robots 禁止其接口路径） | 要求登录后才能阅读的历史帖 | 遵守 robots.txt 并注明出处；作者声明禁止转载的不得转载；遇到验证或封锁即停止 |
| YouTube（播放量采样） | 已接入（`metrics youtube`，经用户 2026-12-07 决定） | 官方 Data API v3：`search.list`（`order=viewCount` + 发布时间窗口）与 `videos.list`（statistics） | 同 YouTube 的 API Key | 免费额度 | 窗口内发布的高播放视频逐条原始数据（播放/点赞/评论/频道/发布时间） | 不存任何聚合数：采样合计只在渲染时现算并附带警示；播放数是视频累计值，窗口只筛发布时间；API 条款限制用数据构造派生指标，故此通道只做量级对比 | 与 `collect youtube` 共享每日搜索预算；`videos.list` 每次 1 单位 |
| Reddit（存档） | 可选，默认关闭 | 第三方公开存档 Arctic Shift：`arctic-shift.photon-reddit.com` 的 `/api/posts/search`（ISO 日期窗口）与 `/api/comments/tree`（按帖取评论树） | 无（匿名 API，工具不直接请求 Reddit 本身） | 免费 | 版块内帖子（标题、正文、入库时分数、评论数、时间戳）与每帖最多 100 条评论（含父子关系）；索引更新延迟接近零（实测当天） | 帖子全文搜索的参数未验证；没有按热度排序的通道；最近 2-3 天帖子分数是入库占位值；不标注语言 | Reddit 政策规定研究用途只能走 Reddit for Researchers 计划、用未经授权的第三方工具做研究属于违规；经用户 2026-12-07 决定接受该风险，改为读公开存档（数据来自志愿者项目，存档方提供删除请求通道）。限速很紧：请求间隔 ≥10 秒，HTTP 422 退避一次后仍被拒即停止 |
| Reddit（人工录入） | 仅人工录入 | 无 | 无 | 无 | 用户在浏览器中阅读后抄录的内容 | 自动采集（经存档的采集除外） | Reddit 政策规定：研究用途只能通过 Reddit for Researchers 计划；用开发者接口或未经授权的第三方工具做研究属于违规 |
| Bilibili | 仅人工录入 | 无 | 无 | 无 | 同上 | 自动采集 | 匿名评论请求被风控拦截；没有面向第三方的官方读取接口 |
| NGA | 仅人工录入 | 无 | 无 | 无 | 同上 | 自动采集 | 匿名请求返回 403；没有面向第三方的官方接口 |
| 百度贴吧 | 仅人工录入 | 无 | 无 | 无 | 同上 | 自动采集 | 匿名请求返回验证码页；百度的声明禁止用软件程序自动获取数据 |
| 小黑盒 | 仅人工录入 | 无 | 无 | 无 | 同上 | 自动采集 | 网页端匿名读不到内容；没有面向第三方的官方接口 |
| 3DM | 仅人工录入 | 无 | 无 | 无 | 同上 | 自动采集 | 论坛对脚本访问返回 JS Cookie 挑战；账号协议禁止用机器人复制内容 |
| 机核 | 仅人工录入 | 无 | 无 | 无 | 同上 | 自动采集 | 讨论与评论依赖无文档的客户端接口 |
| TapTap | 仅人工录入 | 无 | 无 | 无 | 同上 | 自动采集 | 社区帖被 robots.txt 禁止；评价的翻页方式与条款尚未确认 |

各平台结论的依据记录在仓库根目录的 `PHASE1_AUDIT.md` 第 17 节。

## 禁止使用的访问方式

以下方式工具都没有实现，也不要用其他办法补上：

- 登录任何平台，或读取、复用浏览器的 Cookie 与会话。
- 伪装浏览器标识，构造签名或风控参数，绕过验证码、登录墙或限流。
- 通过代理或更换 IP 规避限制。
- 任何付费的第三方数据服务。
- 直接请求 reddit.com 或其站内端点（Reddit 的数据只经 Arctic Shift 存档或人工录入进入证据库）。
- 原项目 last30days 里的匿名 Reddit 端点、yt-dlp、ScrapeCreators、浏览器 Cookie 读取等路径。

## 凭证与配置

| 设置 | 作用 | 默认值 |
|---|---|---|
| `GAME_RESEARCH_DB_PATH` | 证据库路径 | `~/.local/share/game-research/evidence.db` |
| `GAME_RESEARCH_YOUTUBE_API_KEY` | YouTube Data API 的 Key | 未设置，此时不能采集 YouTube |
| `GAME_RESEARCH_KEYS_FILE` | 存放 Key 的文件，权限必须是 600 | `~/.config/game-research/keys.env` |
| `GAME_RESEARCH_YOUTUBE_SEARCH_BUDGET` | 每天允许的搜索次数，上限 100 | 80 |
| `GAME_RESEARCH_ENABLE_KEYLOL` | 设为 `1` 开启其乐 | 关闭 |
| `GAME_RESEARCH_ENABLE_REDDIT_ARCHIVE` | 设为 `1` 开启 Reddit（经 Arctic Shift 存档） | 关闭 |

没有任何设置可以开启其他平台的自动采集。

密钥文件的写法：

```sh
mkdir -p ~/.config/game-research
printf '%s\n' 'GAME_RESEARCH_YOUTUBE_API_KEY=<你的 Key>' > ~/.config/game-research/keys.env
chmod 600 ~/.config/game-research/keys.env
```

不要把 Key 写进对话、命令历史或任何会提交的文件。

## 人工录入的 JSON 格式

`evidence add` 接受一个 JSON 数组，每个对象是一条证据。原文必须逐字抄录。

```json
[
  {
    "platform": "reddit",
    "url": "https://www.reddit.com/r/示例/comments/示例/",
    "kind": "thread",
    "ref": "t1",
    "title": "帖子标题原文",
    "text": "帖子正文原文",
    "text_zh": "中文翻译（可省略）",
    "community": "r/示例",
    "published_at": "2026-11-02",
    "language": "en",
    "author": "作者的公开显示名（可省略）",
    "note": "采集时的说明（可省略）"
  },
  {
    "platform": "reddit",
    "url": "https://www.reddit.com/r/示例/comments/示例/",
    "kind": "comment",
    "thread": "t1",
    "ref": "c1",
    "text": "评论原文",
    "language": "en"
  },
  {
    "platform": "reddit",
    "url": "https://www.reddit.com/r/示例/comments/示例/",
    "kind": "comment",
    "parent": "c1",
    "ref": "c2",
    "text": "回复原文",
    "language": "en"
  }
]
```

字段的含义：

- `platform`：平台标识，取值为 `reddit`、`bilibili`、`nga`、`tieba`、`xiaoheihe`、`3dm`、`gcores`、`taptap`，也可以是 `steam`、`youtube`、`keylol`。
- `url`：原始链接，主机必须属于该平台，否则整批拒绝。
- `kind`：`thread`（帖子、视频、评价）或 `comment`（评论与回复）。
- `ref` 与 `parent`：给本批内的条目起个名字；回复用 `parent` 指向它所回复的评论的 `ref`，`parent` 必须在它之前出现。`thread` 指向评论所属帖子的 `ref`。
- `language`：`en`、`zh-CN` 或 `zh-TW`。
- 没有对应帖子条目的评论，工具会建立一条只含链接的帖子记录。

把数组写入文件，再用 `python3 -m game_research evidence add <run> --game <game> --json evidence.json` 录入。用 `-` 代替文件名时从标准输入读取。

## 留存规则

- **YouTube**：证据保存不超过 30 天。`sync youtube` 会重新核对已到期的评论和视频：仍然在线的刷新保存时间，已经删除的立即清除原文和翻译，只保留"已删除"的记录，报告里相应标注。
- **其乐**：`sync keylol` 以同样的方式复核帖子。
- **Reddit（存档）**：第一版不参与同步；存档有按编号查帖的接口，后续可加复核。
- **Steam**：条款没有留存期限，也没有按编号复核评价的接口，因此不参与同步。
- **人工录入的证据**：由研究者自行判断是否仍然有效，工具不发起请求。
- 证据库只保存在本机。没有用户的明确同意，不上传、不发布。
