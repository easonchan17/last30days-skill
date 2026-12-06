# 阶段一审计报告 · last30days-skill v4.9.0 数据访问方式

**状态：阶段一已完成，并于 2026-12-06 获得用户确认（7 项决策按推荐批准，见 §16.1）。阶段 1.5（缺失平台的接入可行性调查）已完成，结果见 §17；其中 Reddit 的结论推翻了决策 1 的前提，经 §17.13 的修订建议，用户重新批准：Reddit 只做人工录入、Arctic Shift 从保留清单去掉（§17.13 修订即生效方案）。阶段二范围（§18）已获用户批准（其乐列为可选、机核 RSS 不纳入），改造已于 2026-12-06 实施并交付，交付报告见 `DELIVERY.md`。** 阶段一为只读审计：未修改任何项目文件，未运行引擎，未向任何平台发起数据请求，未读取本机 `~/.config`、浏览器 Cookie 或 Keychain 的内容。阶段 1.5 的方法与请求范围见 §17.0。

| 项 | 值 |
|---|---|
| 审计对象 | `easonchan17/last30days-skill`（上游 `mvanhorn/last30days-skill` 的 fork），提交 `f9dadcaf`，版本 4.9.0，1721 commits |
| 审计日期 | 2026-12-06 |
| 引擎位置 | `skills/last30days/scripts/`（Python 3.12+，运行时零第三方依赖：`pyproject.toml` 中 `dependencies = []`） |
| 代码规模 | Python 约 12 万行（`lib/pipeline.py` 单文件 9810 行），另有 Go MCP 服务与 Rust 加速 crate |
| 依据约定 | 下文 `文件:行号` 均相对 `skills/last30days/scripts/` |

---

## 0. 可信度标记与核验方式

- **已确认**：读到了对应源码行。
- **部分确认**：调用路径已确认，但外部行为、条款或价格只部分核实。
- **未确认**：仓库内无法判定，且本次未做外部核实。

做法：以源码为准，追踪 `last30days.py` → `lib/pipeline.py` → 各源模块 → `lib/http.py` 的真实调用链，不以 README / SKILL.md 的声明为据。与目标最相关、风险最高的部分由我逐行精读（配置与同意门控、Cookie/浏览器家族、Reddit 全家族、YouTube 关键参数、X 后端顺序、网页搜索层、存储结构、首次引导）；X 家族、短视频、社区源、基础设施四组由并行子代理追踪，我对其中约 30 条关键结论回到源码抽样复核，全部一致。

外部核实（仅用于第三方服务调查与建议部分，2026-12-06 在线读取原文）：Reddit Data API Wiki、YouTube 服务条款与 API Developer Policies、Steamworks Web API 文档、ScrapeCreators 官网、Arctic Shift 仓库说明。其余外部事实一律标为未确认。

---

## 1. 结论摘要

1. **项目里只有 2 个文档优先平台有适配器。** 文档 5.2 列出的 11 个候选平台中，只有 Reddit 和 YouTube 存在；Steam、Bilibili、NGA、贴吧、其乐、3DM、小黑盒、TapTap、机核在源码中完全不存在（Bilibili 仅在 `lib/cjk.py:8` 的注释里出现一次）。项目里现成的中文源只有掘金、V2EX、小红书（均为 opt-in）。
2. **Reddit 和 YouTube 在本项目内没有任何官方 API 路径。** Reddit 默认走匿名访问站内未文档化端点并伪装浏览器 UA；YouTube 默认走 yt-dlp（代码自述用 android 客户端"绕过 bot-gate"）。
3. **Cookie / 登录态路径全部存在，但默认关闭。** X（bird）、Reddit 登录会话、Truth Social、agentcookie 边车、Chrome CDP 都需要显式同意或手工提供凭证；`FROM_BROWSER=off` 是全局否决开关。
4. **"自动产生费用"的触发点有三类**：保存 ScrapeCreators Key 后的自动回填（Reddit 免费结果少于 5 条、YouTube 少于 3 条）；任一 AI 供应商 Key 存在时自动启用托管模型做规划与重排序；X / 搜索的付费后端在 Key 存在时自动进入链路。
5. **首次运行引导会自动安装仓库之外的二进制**（`brew install yt-dlp`、npm 包 `@mvanhorn/printing-press-library@0.1.27` 的 5 个 CLI、上游 GitHub Releases 的预编译 `last30days-core`），并主动推销 ScrapeCreators。
6. **引擎的裁剪逻辑与研究目标相反**：标题不含话题名的帖子会被丢弃、有相关性下限、每帖只取热门评论、无回复关系持久化。它为"近 30 天热点聚类"设计，不适合直接当"完整讨论证据采集器"。
7. **多语言能力为零**：没有翻译、没有多语言查询生成；多处硬编码 `Accept-Language: en-US`，YouTube 字幕语言默认 `en,es,pt`。
8. **文档声明与源码不符两处**：SKILL.md 声称的"OpenAI Responses 作为 Reddit 回退"在源码中找不到调用路径；ScrapeCreators 免费额度在代码里同时出现"100 次"和"10,000 次"两种说法，供应商官网当天显示的是"100 免费 credits + 可领取至多 7,000"。
9. **已核实的三条平台条款会直接约束文档的设计**：Reddit 要求 OAuth、要求删除已删除内容并建议 48 小时内清理存储的用户数据；YouTube 服务条款禁止自动化访问；YouTube API 客户端不得同时抓取或使用抓取得来的数据，非授权数据存储不超过 30 天。文档 5.4 / 5.5 / 5.10 的"原始证据长期保存"需要补一条留存与删除策略。
10. **零付费、零 Cookie 的运行配置是可行的**（见 §12.3），但需要明确写入一组真实存在的开关，并跳过首次引导。

---

## 2. 项目实际支持的平台清单

依据 `pipeline.available_sources`（`lib/pipeline.py:852-1067`）及 `run()` 中的增删（`lib/pipeline.py:3043-3098`）。

**默认启用（全新克隆、无任何配置、不传 `--search`）**

- `reddit`：仅无 Key 层（站内搜索、网页搜索兜底、Arctic Shift、shreddit 评论）
- `hackernews`、`polymarket`、`github`（匿名层）
- `corpus`：仅当配置了本地语料目录

**安装即启用**

- `youtube`、`tiktok`、`instagram`：yt-dlp 在 PATH 上即启用（TikTok / Instagram 走"搜索发现 URL + yt-dlp"的无 Key 通道）；首次引导会用 Homebrew 自动安装 yt-dlp（`lib/setup_wizard.py:171-200`）
- `digg`、`arxiv`、`techmeme`、`news_rss`：各自的 `*-pp-cli` 在 PATH 上即启用；首次引导会自动安装（`lib/setup_wizard.py:420-427`）

**凭证存在即自动启用**

- `x`（任一可用后端）、`bluesky`、`truthsocial`、`grounding`（付费搜索 Key，或无原生搜索宿主时的兜底）
- 托管模型规划与重排序：Gemini / OpenAI / xAI / OpenRouter 任一 Key 存在即启用（`lib/providers.py:517-553`）
- GitHub 评论补全：存在 Token 时

**按话题形态自动触发**

- `jobs`（招聘通道）：首字母大写、不超过 4 个词、不含问号和通用词的话题被判定为"公司形态"（`lib/company_resolve.py:155-174`），引擎自行规划时自动加入（`lib/pipeline.py:3043,3057-3058`）。英文游戏名（如 "Stardew Valley"）会命中；中文话题不命中
- `wikidata` 查询：同上话题形态（`lib/company_resolve.py:222`）
- `patents`、`yahoo_finance`：话题解析为上市公司时（SECURITY.md:46-48）
- `stocktwits`：金融话题（`lib/pipeline.py:3038,910-912`）

**Opt-in（需 `INCLUDE_SOURCES` 或每次运行的参数）**

`dripstack`、`devto`、`v2ex`、`juejin`、`perplexity`、`linkedin`、`trustpilot`、`amazon`、`meta_ads`、`xiaohongshu`、`threads`、`pinterest`、`telegram`、`xapi`、`grok`、`parallel-mcp`、Reddit 登录会话

**文档声明支持，源码调用路径未确认**

- "Legacy Reddit fallback: OpenAI Responses API"（`skills/last30days/SKILL.md:232`）：在 `lib/reddit*.py`、`lib/pipeline.py`、`lib/http.py`、`last30days.py` 中均无对应调用路径
- `APIFY_API_TOKEN`（SKILL.md frontmatter）：`lib/env.py:2467-2475` 注明为 legacy alias，从未接线

---

## 3. 平台访问方式矩阵

每条访问路径一行。列含义：**访问方式**用 research.md §3.4 的分类；**默认状态**指全新配置下的行为；**账号风险**指个人账号被限制的可能性（不编造概率，只分无 / 低 / 中 / 高并说明依据）。

### 3.1 Reddit

| # | 访问路径 | 模块 · 入口 | 实际地址 | 访问方式 | 认证 / 凭证来源 | 默认状态 | 个人登录态 | Cookie/Session | 第三方 / 费用 | 账号风险 | 源码依据 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| R1 | 登录会话层 | `lib/reddit_session.py` · `session_for`、`Session.fetch` | `https://www.reddit.com/svc/shreddit/search/`（posts / comments / communities）；`https://www.reddit.com/comments/{id}.json` | Cookie/Session | 浏览器 Cookie 库中的 `reddit_session`，只发往 reddit.com | **Opt-in**：`REDDIT_BROWSER_CONSENT=true` + `REDDIT_FROM_BROWSER=<浏览器>`；定时任务、Grok Bot、托管后端默认禁用 | 是 | 是（读取浏览器 Cookie） | 无 / 免费 | 高（个人账号被用于自动化读取） | `lib/env.py:1383-1396,1448-1471,1489-1517`；`lib/reddit_session.py:58-71,254-306,347-388`；`lib/http.py:2776-2826` |
| R2 | 站内搜索（无 Key） | `lib/reddit_search.py` · `search` | `https://www.reddit.com/svc/shreddit/search/?q=&type=posts&t=&sort=`；`/svc/shreddit/r/{sub}/search/` | 匿名公开访问（站内未文档化端点，伪装 Chrome UA） | 无 | **默认** | 否 | 否 | 无 / 免费 | 无 | `lib/reddit_search.py:35,207-230,335-357`；`lib/http.py:2261-2312,2442-2473,2559-2670` |
| R3 | 子版列表 | `lib/reddit_listing.py` · `fetch_listings` | `https://www.reddit.com/svc/shreddit/community-more-posts/{sort}/?name={sub}`；`https://www.reddit.com/r/all/{sort}/` | 匿名公开访问（未文档化端点） | 无 | 条件：指定子版、专属子版或搜索结果不足时 | 否 | 否 | 无 / 免费 | 无 | `lib/reddit_listing.py:1-13,222-243,269-296` |
| R4 | 评论 | `lib/reddit_shreddit.py` · `fetch_comments` | `https://www.reddit.com/svc/shreddit/comments/r/{sub}/t3_{id}?sort=top` | 匿名公开访问（未文档化端点） | 无 | 默认（对高分帖补全评论） | 否 | 否 | 无 / 免费 | 无 | `lib/reddit_shreddit.py:1-16,138-150,383-470` |
| R5 | 网页搜索兜底 | `lib/reddit_discover.py` · `web_refs` | `site:reddit.com <话题>` 经 Brave、DuckDuckGo、Startpage 的 HTML 结果页（可选 SearXNG） | 匿名公开访问（抓取搜索引擎结果页） | 无（浏览器 UA） | 默认（站内搜索不足时） | 否 | 否 | 搜索引擎 / 免费 | 无 | `lib/reddit_discover.py:1-21,322-393`；`lib/web_search_keyless.py:402-503` |
| R6 | Arctic Shift 存档 | `lib/reddit_arctic.py` · `fetch_scores`、`fetch_listings`、`fetch_comment_tree`；`lib/reddit_hydrate.py` · `hydrate` | `https://arctic-shift.photon-reddit.com/api/posts/ids`；`/api/posts/search`；`/api/comments/tree` | 第三方数据服务（社区存档，无 Key） | 无 | 默认（补全分数与评论兜底） | 否 | 否 | Arctic Shift / 免费 | 无 | `lib/reddit_arctic.py:1-40,314,557,917`；`lib/reddit_hydrate.py:1-46,417` |
| R7 | ScrapeCreators | `lib/reddit.py` · `search_and_enrich`、`_global_search`、`_subreddit_search`、`fetch_post_comments` | `https://api.scrapecreators.com/v1/reddit/search`；`/subreddit/search`；`/post/comments` | 第三方数据服务（供应商自述为 scraping API） | `x-api-key: SCRAPECREATORS_API_KEY` | **自动回填**：有 Key 且免费路径不足 5 条（`LAST30DAYS_REDDIT_SC_MIN_ITEMS`）；或 `LAST30DAYS_REDDIT_BACKEND=scrapecreators` 设为主路径 | 否 | 否 | ScrapeCreators / 按 credit 计费 | 无 | `lib/reddit.py:1-7,168-183,696,755,807`；`lib/pipeline.py:8474-8686`；`lib/env.py:2003-2035` |
| R8 | 公共 `.json` 搜索 | `lib/reddit_public.py` · `search` | `https://www.reddit.com/search.json`；`/r/{sub}/search.json` | 匿名公开访问 | 无（浏览器 UA） | **未接入生产路径**（代码注明 2026-05-28 起匿名 403） | 否 | 否 | 无 / 免费 | 无 | `lib/reddit_public.py:1-12,61-124` |
| R9 | 线程 `.json` 抓取 | `lib/reddit_enrich.py` · `fetch_thread_data` | `https://www.reddit.com{path}.json?raw_json=1` | 匿名公开访问 | 无（UA `last30days-skill/3.0`） | 条件（模块自述"429 频发"） | 否 | 否 | 无 / 免费 | 无 | `lib/reddit_enrich.py:1-7,189-224`；`lib/http.py:2837-2864` |
| R10 | 宿主提供的线程清单 | `lib/reddit_envelope.py` · `read` | 无网络（读本地 JSON，只取 URL / id，再经 R1、R6 补全） | 不适用 | 无 | 每次运行 `--reddit-threads <file>` | 否 | 否 | 无 | 无 | `lib/reddit_envelope.py:1-36,560`；`lib/pipeline.py:8511` |
| R11 | OpenAI Responses 回退 | 无 | `api.openai.com/v1/responses` | 未知 | — | — | — | — | — | — | 文档声明支持，源码调用路径未确认（`skills/last30days/SKILL.md:232`） |

Reddit 分支的真实顺序（`lib/pipeline.py:8474-8686` 调用 `lib/reddit_keyless.py:720-923`）：宿主清单 → 登录会话（若有同意）→ 站内搜索 → 网页搜索兜底 → 子版列表 → Arctic Shift 补分数 → shreddit 评论（失败回退 Arctic Shift）→ 免费结果不足且有 ScrapeCreators Key 时付费回填。**项目内不存在 Reddit 官方 Data API（OAuth）路径。**

### 3.2 X / Twitter

默认链路顺序 `bird → xai → xurl → xquik`（`lib/env.py:1871`）；`grok`、`xapi` 为 opt-in（`lib/env.py:1879`）。

| # | 访问路径 | 模块 · 入口 | 实际地址 | 访问方式 | 认证 / 凭证来源 | 默认状态 | 个人登录态 | Cookie/Session | 第三方 / 费用 | 账号风险 | 源码依据 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| X1 | bird（内嵌 JS 客户端） | `lib/bird_x.py` · `search_x` → `lib/vendor/bird-search/bird-search.mjs` | `POST https://x.com/i/api/graphql/{queryId}/SearchTimeline`；queryId 从 x.com 页面与 `abs.twimg.com` 的 JS 刷新 | Cookie/Session（非官方私有接口，模拟 Web 客户端） | `auth_token` + `ct0` Cookie、`x-csrf-token`、硬编码的 Web 公共 Bearer。来源顺序：env `AUTH_TOKEN`/`CT0` → agentcookie 边车 → Chrome CDP → 浏览器 Cookie 库 | 链首，但需要 Cookie 对：需 `FROM_BROWSER` + `BROWSER_CONSENT`，或手工提供 | 是 | 是 | 无 / 免费 | **高**（个人会话自动化调用私有接口；被拒后轮换到下一个浏览器的会话） | `lib/bird_x.py:154-167,178-203,578-632,735-744`；`lib/vendor/bird-search/lib/twitter-client-base.js:182-198`；`twitter-client-search.js:108`；`lib/env.py:1269-1347,1705-1755` |
| X2 | xAI live search | `lib/xai_x.py` · `search_x` | `https://api.x.ai/v1/responses` | 官方 API + API Key | `Authorization: Bearer XAI_API_KEY` | 链次（默认第 2）：有 Key 即自动 | 否 | 否 | xAI / 付费（代码未标价） | 低 | `lib/xai_x.py:32,182,220-261` |
| X3 | xurl（X 官方 CLI） | `lib/xurl_x.py` · `search_x` | 本地 `xurl` 二进制 → X API v2 search/recent（URL 由 CLI 构造） | 官方 API + API Key（app-only bearer） | `~/.xurl/auth.yml` | 链次（默认第 3）：CLI 已安装且已配置 | 否 | 否 | 无 / 免费（需 X 开发者 App） | 低 | `lib/xurl_x.py:3-9,249-257,373-467` |
| X4 | xquik | `lib/xquik.py` · `search_xquik` | `https://xquik.com/api/v1/x/tweets/search` | 第三方数据服务 | `X-Api-Key: XQUIK_API_KEY` | 链尾（默认第 4）：有 Key 即自动 | 否 | 否 | xquik / 付费 | 无 | `lib/xquik.py:31,233,362-384` |
| X5 | X API v2 直连 | `lib/x_api.py` · `search_x` | `https://api.x.com/2/tweets/search/all` → `/tweets/search/recent` | 官方 API + API Key（app-only bearer） | `Authorization: Bearer X_BEARER_TOKEN` | **Opt-in**：`LAST30DAYS_X_BACKEND=xapi` 或 `LAST30DAYS_X_API_OPT_IN=1` | 否 | 否 | 无 / 按 credit 计量 | 低 | `lib/x_api.py:3-4,32-34,79,477-662`；`lib/env.py:1873-1879,1981-1987` |
| X6 | grok CLI | `lib/grok_x.py` · `search_x` → `_research_argv` | 本地 `grok` 二进制（生产端点在 CLI 内部，仓库不可见） | 官方 API + 其他官方认证（个人 xAI 账号 OIDC 登录态） | `~/.grok/auth.json` | **Opt-in**：`LAST30DAYS_X_BACKEND=grok` | 是 | 是（CLI 登录态文件） | xAI / 消耗 Grok 订阅额度 | 中 | `lib/grok_x.py:1-9,160-165,289-371,917-932` |
| X7 | 宿主 X 信封 | `lib/x_envelope.py` · `read` | 无网络（读本地 JSON；抓取由宿主完成） | 未知（引擎侧无网络） | 无 | 每次运行 `--x-posts <file>` | 视宿主 | 视宿主 | 视宿主 | 视宿主 | `lib/x_envelope.py:488`；`lib/pipeline.py:8687-8695` |

X6 备注（已确认）：引擎以 `--permission-mode bypassPermissions` 启动 grok 子进程，同时用 `--disallowed-tools` 禁用了读写与代理工具，并在一次性 HOME 沙箱中运行（`lib/grok_x.py:347-371,917-932`）。这是审计发现，供你判断是否保留该后端。

### 3.3 YouTube

| # | 访问路径 | 模块 · 入口 | 实际地址 | 访问方式 | 认证 / 凭证来源 | 默认状态 | 个人登录态 | Cookie/Session | 第三方 / 费用 | 账号风险 | 源码依据 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Y1 | yt-dlp 搜索 | `lib/youtube_yt.py` · `search_youtube` | `yt-dlp --ignore-config --no-cookies-from-browser ytsearch{N}:{话题} --dump-json` | 匿名公开访问（第三方提取器，非官方工具） | 无 | **默认**（yt-dlp 在 PATH；首次引导自动安装） | 否 | 否 | yt-dlp / 免费 | 无 | `lib/youtube_yt.py:644-665,1019-1032` |
| Y2 | yt-dlp 评论 | `lib/youtube_yt.py` · `_ytdlp_comments_result` | `yt-dlp --write-comments ... youtube:comment_sort=top;max_comments=N,N,0,0` | 匿名公开访问（第三方提取器） | 无 | **默认**（对互动量前 3 的视频） | 否 | 否 | yt-dlp / 免费 | 无 | `lib/youtube_yt.py:2256,2322-2348`；`lib/env.py:2272-2295` |
| Y3 | yt-dlp 字幕 | `lib/youtube_yt.py` · `_fetch_transcript_ytdlp` | `yt-dlp --write-subs --write-auto-subs --sub-lang <语言>` | 匿名公开访问 | 无 | 默认 | 否 | 否 | yt-dlp / 免费 | 无 | `lib/youtube_yt.py:83,1548-1679` |
| Y4 | 观看页抓取兜底 | `lib/youtube_yt.py` · `_fetch_transcript_direct` | `https://www.youtube.com/watch?v={id}` 及字幕 VTT | 匿名公开访问（伪装 Chrome UA） | 无 | 条件（本地 yt-dlp 失败时） | 否 | 否 | 无 / 免费 | 无 | `lib/youtube_yt.py:1148-1201,1251-1367` |
| Y5 | SSH 出口路由 | `lib/youtube_yt.py` · `_fetch_transcript_ytdlp_via_ssh`、`_wrap_ytdlp_cmd` | `ssh -o BatchMode=yes -- <主机> yt-dlp ...` | 匿名公开访问（经用户 SSH 主机出口） | 用户的 SSH 密钥 | **Opt-in**：`LAST30DAYS_YOUTUBE_SSH_HOST` | 否 | 否 | 无 | 无（风险落在 SSH 主机 IP） | `lib/youtube_yt.py:600-628,714-743,1370-1422` |
| Y6 | ScrapeCreators 搜索回填 | `lib/youtube_yt.py` · `_sc_youtube_search` | `https://api.scrapecreators.com/v1/youtube/search` | 第三方数据服务 | `x-api-key` | **自动回填**：有 Key 且免费结果不足 3 条（`LAST30DAYS_YT_SC_MIN_ITEMS`），且未钉 `LAST30DAYS_YOUTUBE_BACKEND=yt-dlp` | 否 | 否 | ScrapeCreators / 付费 | 无 | `lib/youtube_yt.py:2527,2675-2698`；`lib/env.py:2008-2009,2338-2347` |
| Y7 | ScrapeCreators 字幕补救 | `lib/youtube_yt.py` · `_sc_fetch_transcript` | `/v1/youtube/video/transcript` | 第三方数据服务 | `x-api-key` | 条件（有 Key 且免费字幕为空，有上限） | 否 | 否 | ScrapeCreators / 付费 | 无 | `lib/youtube_yt.py:1682-1723,1828-1855,2729-2798` |
| Y8 | ScrapeCreators 评论 | `lib/youtube_yt.py` · `_fetch_video_comments` | `/v1/youtube/video/comments` | 第三方数据服务 | `x-api-key` | **Opt-in**：无 yt-dlp 且 `youtube_comments` 在 INCLUDE_SOURCES 中 | 否 | 否 | ScrapeCreators / 付费 | 无 | `lib/youtube_yt.py:2450-2462` |

Y1 的默认参数中有两条需要你知情（已确认）：`lib/youtube_yt.py:648` 注释"Default is `android`, which bypasses the web bot-gate without cookies"；`lib/youtube_yt.py:603-606` 说明 SSH 路由用于"bypasses YouTube's bot-wall on datacenter IPs"。二者都属于 research.md §4.2 默认禁止的"规避平台限制"。

### 3.4 通用网页搜索

| # | 访问路径 | 模块 · 入口 | 实际地址 | 访问方式 | 认证 / 凭证来源 | 默认状态 | 第三方 / 费用 | 源码依据 |
|---|---|---|---|---|---|---|---|---|
| W1 | Brave Search API | `lib/grounding.py` · `brave_search` | `https://api.search.brave.com/res/v1/web/search` | 官方 API + API Key | `BRAVE_API_KEY` | 自动第 1（有 Key） | Brave / 付费（免费额度未在代码注明） | `lib/grounding.py:54-103`；`lib/backends.py:68` |
| W2 | Exa | `lib/grounding.py` · `exa_search` | `https://api.exa.ai/search` | 第三方数据服务 | `EXA_API_KEY` | 自动第 2 | Exa / 付费 | `lib/grounding.py:112-220` |
| W3 | Serper | `lib/grounding.py` · `serper_search` | `https://google.serper.dev/search` | 第三方数据服务（Google 结果封装） | `SERPER_API_KEY` | 自动第 3 | Serper / 付费 | `lib/grounding.py:255-294` |
| W4 | Parallel | `lib/grounding.py` · `parallel_search` | `https://api.parallel.ai/v1/search` | 第三方数据服务 | `PARALLEL_API_KEY` | 自动第 4 | Parallel / 付费 | `lib/grounding.py:301-344` |
| W5 | 无 Key HTML 搜索 | `lib/web_search_keyless.py` · `keyless_search` | `search.brave.com/search`、`html.duckduckgo.com/html/`、`www.startpage.com/sp/search`、可选 SearXNG | 匿名公开访问（抓取结果页） | 无（浏览器 UA） | 无付费 Key 且宿主无原生搜索时兜底 | 搜索引擎 / 免费 | `lib/web_search_keyless.py:12-34,52,87-88,116`；`lib/env.py:2358-2381` |
| W6 | Parallel MCP | `lib/parallel_mcp.py` · `search` | `https://search.parallel.ai/mcp` | 第三方数据服务 | 可选 `PARALLEL_API_KEY` | Opt-in：`--web-backend parallel-mcp` | Parallel / 付费 | `lib/parallel_mcp.py:20,443-444,587` |
| W7 | Jina Reader | `lib/web_fetch_keyless.py` · `fetch_markdown` | `https://r.jina.ai/{url}` | 第三方数据服务 | 无 | 未找到生产调用方（仅测试引用） | Jina / 免费 | `lib/web_fetch_keyless.py:1-27,122-152` |

W5 的行为（已确认）：遇到 403 标记为 blocked、429 或挑战页标记为 throttled，然后换下一个 rung，不尝试破解挑战（`lib/web_search_keyless.py:109-124,506-545`）。

### 3.5 其他社区与中文源

| # | 平台 | 模块 · 入口 | 实际地址 | 访问方式 | 认证 / 凭证来源 | 默认状态 | 个人登录态 | Cookie/Session | 第三方 / 费用 | 账号风险 | 源码依据 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| H1 | Hacker News（搜索） | `lib/hackernews.py` · `search_hackernews`、`_fetch_item_comments` | `https://hn.algolia.com/api/v1/search`；`/api/v1/items/{id}` | 第三方数据服务（Algolia 的 HN 索引，无 Key） | 无 | **默认** | 否 | 否 | Algolia / 免费 | 无 | `lib/hackernews.py:25-28,88,425` |
| H2 | Hacker News（官方 Firebase） | `lib/hackernews.py` · `_fetch_hn_kids` | `https://hacker-news.firebaseio.com/v0/item/{id}.json` | 匿名公开访问（官方 Firebase API） | 无 | 默认（评论排序辅助） | 否 | 否 | 无 / 免费 | 无 | `lib/hackernews.py:30,369` |
| G1 | GitHub（匿名） | `lib/github.py` · `search_github` | `https://api.github.com/search/issues` 等 | 官方 API + API Key（匿名层无需 Key） | 无 | **默认** | 否 | 否 | 无 / 免费 | 无 | `lib/github.py:28,333,386-420` |
| G2 | GitHub（令牌） | `lib/github.py` · `_resolve_token` | 同上 | 官方 API + API Key（个人令牌） | `GITHUB_TOKEN`，或回退到本机 `gh auth token` 的登录态 | 存在即自动 | 是 | 否 | 无 / 免费 | 低（取决于令牌权限范围） | `lib/github.py:54-71,102-104` |
| B1 | Bluesky | `lib/bluesky.py` · `search_bluesky` | `https://bsky.social/xrpc/com.atproto.server.createSession`；`https://api.bsky.app/xrpc/app.bsky.feed.searchPosts` | 官方 API + 其他官方认证（App Password） | `BSKY_HANDLE` + `BSKY_APP_PASSWORD` → `accessJwt` Bearer | 凭证存在即自动 | 是 | 否 | 无 / 免费 | 低-中（只读搜索） | `lib/bluesky.py:9-11,28-30,233-238,617-667`；`lib/env.py:2398-2403` |
| T1 | Truth Social | `lib/truthsocial.py` · `search_truthsocial` | `https://truthsocial.com/api/v2/search` | Cookie/Session（登录会话 Bearer，并伪装浏览器 UA 通过 Cloudflare） | `TRUTHSOCIAL_TOKEN`（从浏览器开发者工具手工提取）；设置了 FROM_BROWSER 时引擎也会读取 `.truthsocial.com` 的 `_session_id` | Token 存在即自动 | 是 | 是 | 无 / 免费 | 高 | `lib/truthsocial.py:1-5,15,98-108`；`lib/env.py:1354-1375,2406-2411` |
| P1 | Polymarket | `lib/polymarket.py` · `search_polymarket` | `https://gamma-api.polymarket.com/public-search`；`/events` | 匿名公开访问（官方公开 API） | 无 | **默认** | 否 | 否 | 无 / 免费 | 无 | `lib/polymarket.py:4,20,574-623` |
| D1 | dev.to | `lib/devto.py` · `search_devto` | `https://dev.to/api/articles`；`/api/articles/search`；`/api/comments` | 匿名公开访问（官方 Forem 公共 API） | 无 | Opt-in | 否 | 否 | 无 / 免费 | 无 | `lib/devto.py:3,13-16,39-42,215` |
| V1 | V2EX 搜索 | `lib/v2ex.py` · `search_v2ex` | `https://www.sov2ex.com/api/search` | 第三方数据服务（社区全文索引） | 无 | Opt-in | 否 | 否 | SOV2EX / 免费 | 无 | `lib/v2ex.py:7-11,19-20,37,85` |
| V2 | V2EX 回复 | `lib/v2ex.py` · `_fetch_replies` | `https://www.v2ex.com/api/replies/show.json?topic_id=` | 匿名公开访问（官方公开 API v1） | 无 | Opt-in（随 V1，只取前 3 帖） | 否 | 否 | 无 / 免费 | 无 | `lib/v2ex.py:12-14,38,174` |
| J1 | 掘金 | `lib/juejin.py` · `search_juejin`、`_fetch_comments` | `https://api.juejin.cn/search_api/v1/search?aid=2608`；`/interact_api/v1/comment/list?aid=2608` | 匿名公开访问（Web 客户端接口，未文档化） | 无 | Opt-in | 否 | 否 | 无 / 免费 | 无 | `lib/juejin.py:1-22,35-38,130,255` |
| N1 | 小红书 | `lib/xiaohongshu_api.py` · `search_feeds` | `{XIAOHONGSHU_API_BASE}/api/v1/feeds/search`；`/api/v1/login/status`（默认 `http://localhost:18060`） | 第三方数据服务（`xpzouying/xiaohongshu-mcp` 中继，需已登录会话） | 引擎不发送凭证；中继必须处于已登录状态 | Opt-in ×2：INCLUDE_SOURCES + 可达且已登录的中继 | 是 | 是（在中继内部） | 第三方开源中继 / 免费 | 中-高（风险在仓库之外） | `lib/xiaohongshu_api.py:1-6,221-243`；`lib/env.py:100-103,2670-2692` |

### 3.6 短视频与其他 opt-in 第三方源

| # | 平台 | 模块 · 入口 | 实际地址 | 访问方式 | 认证 | 默认状态 | 费用 | 源码依据 |
|---|---|---|---|---|---|---|---|---|
| K1 | TikTok（ScrapeCreators） | `lib/tiktok.py` | `/v1/tiktok/search/keyword`、`/search/hashtag`、`/v3/tiktok/profile/videos`、`/video/transcript`、`/video/comments` | 第三方数据服务 | `x-api-key` | 有 Key 即默认；评论需 `tiktok_comments` | 付费 | `lib/tiktok.py:6,202-427,651` |
| K2 | TikTok 公开评论接口 | `lib/tiktok.py` · `_fetch_public_comments` | `https://www.tiktok.com/api/comment/list/` | 匿名公开访问（浏览器 UA + Referer） | 无 | **默认**（`LAST30DAYS_TIKTOK_PUBLIC_COMMENTS` 默认 on） | 免费 | `lib/tiktok.py:695-731`；`lib/env.py:2298-2301` |
| K3 | TikTok / Instagram 无 Key 通道 | `lib/shortform_oss.py` · `search` | 搜索引擎发现 URL → `yt-dlp --dump-json` | 匿名公开访问（第三方提取器） | 无 | 自动：yt-dlp 已安装即启用 | 免费 | `lib/shortform_oss.py:283-404,560-571,640`；`lib/env.py:2422-2476,2558-2568` |
| I1 | Instagram（ScrapeCreators） | `lib/instagram.py` | `/v2/instagram/reels/search`、`/v1/instagram/user/reels`、`/v1/google/search`、`/v1/instagram/post`、`/v2/instagram/media/transcript`、`/v2/instagram/post/comments` | 第三方数据服务 | `x-api-key` | 有 Key 即默认；评论需 `instagram_comments` | 付费 | `lib/instagram.py:6,133-331,420-548,730-801,1043` |
| L1 | LinkedIn | `lib/linkedin.py` · `search_linkedin` | `/v1/linkedin/search/posts`；`/v1/linkedin/profile` | 第三方数据服务 | `x-api-key` | Opt-in | 付费 | `lib/linkedin.py:4-5,22,190,273-279` |
| O1 | Threads / Pinterest / Telegram / Meta Ad Library | `lib/threads.py`、`lib/pinterest.py`、`lib/telegram.py`、`lib/meta_ads.py` | `/v1/threads/search`；`/v1/pinterest/search`；`/v1/telegram/channel/posts`；`/v1/facebook/adLibrary/...` | 第三方数据服务 | `x-api-key` | Opt-in | 付费 | `lib/pipeline.py:1020-1062` |
| A1 | Amazon | `lib/amazon.py` + `lib/brightdata.py` | 本地 `brightdata` CLI → Bright Data 数据集 | 第三方数据服务 | `BRIGHTDATA_API_KEY`（经子进程环境传入） | Opt-in ×2 | 付费（按 credit） | `lib/amazon.py:18-20,42-43`；`lib/brightdata.py:23-27,157-159,261-299` |
| TP1 | Trustpilot | `lib/trustpilot.py` · `search_trustpilot` | 本地 `trustpilot-pp-cli` | 浏览器自动化 + Cookie/Session（在 CLI 内部：启动 Chrome 采集 `aws-waf-token`） | CLI 自有会话库 | Opt-in ×3 | CLI 来自仓库外的 npm 包 | `lib/trustpilot.py:1-31,78,167-180,407-436` |
| PX1 | Perplexity | `lib/perplexity.py` | `https://api.perplexity.ai/v1/agent`；`/search` | 官方 API + API Key | `PERPLEXITY_API_KEY` | Opt-in（模块自述"paid and opt-in"） | 付费 | `lib/perplexity.py:3,19-21`；`lib/pipeline.py:980-983` |

### 3.7 外部 CLI（Printing Press 系列）与意图触发通道

| # | 来源 | 模块 · 入口 | 实际地址 | 访问方式 | 默认状态 | 说明 | 源码依据 |
|---|---|---|---|---|---|---|---|
| C1 | Digg | `lib/digg.py` | `digg-pp-cli search --since Nd --agent --limit N -- <查询>` | **未知**（外部二进制） | CLI 在 PATH 即启用 | 引擎不传凭证；CLI 的网络端点在仓库内不可见 | `lib/digg.py:61,204-220,369-380`；`lib/health.py:165` |
| C2 | arXiv | `lib/arxiv.py` | `arxiv-pp-cli query ...` | 匿名公开访问（经外部 CLI） | 同上 | 代码自述"open Atom API, no auth" | `lib/arxiv.py:3,108-121,204` |
| C3 | Techmeme | `lib/techmeme.py` | `techmeme-pp-cli search ...` | 匿名公开访问（经外部 CLI） | 同上 | 代码引用了 `d3results.jsp` 归档搜索 | `lib/techmeme.py:118-125,139-161,238` |
| C4 | News RSS | `lib/news_rss.py` | `news-rss-pp-cli news ...` → Google News RSS / Bing News RSS / OPML | RSS（经外部 CLI） | 同上 | — | `lib/news_rss.py:3-7,120-142` |
| C5 | Yahoo Finance | `lib/yahoo_finance.py` | `yahoo-finance-pp-cli` | 匿名公开访问（经外部 CLI，端点未知） | CLI 在 PATH 且话题解析为上市公司 | 与游戏研究无关 | `lib/yahoo_finance.py:2-11,135-150` |
| CO1 | Wikidata | `lib/company_resolve.py` · `resolve_company` | `https://www.wikidata.org/w/api.php` | 匿名公开访问（官方 API） | 自动：公司形态话题 | 发送话题文本 | `lib/company_resolve.py:98-101,155-174,210-222` |
| JB1 | 招聘通道 | `lib/jobs.py`、`lib/job_boards/*`、`lib/employer_site.py` | 公司招聘页、ATS 公开 API 等 | 匿名公开访问（**默认不遵守 robots.txt 的禁止规则**） | 自动：公司形态话题且引擎自行规划时 | 与游戏研究无关 | `lib/pipeline.py:3043,3057-3098`；`lib/job_boards/robots.py:1-8` |
| PA1 | 美国专利 | `lib/patents.py` | `https://ppubs.uspto.gov` | 匿名公开访问（浏览器式 UA / Referer） | 公司话题解析成功时 | 与游戏研究无关 | `lib/patents.py:59-87,373-378` |
| S1 | StockTwits | `lib/stocktwits.py` | `https://api.stocktwits.com/api/2/...` | 匿名公开访问（官方公开 API） | 仅金融话题 | 与游戏研究无关 | `lib/stocktwits.py:14-16,219` |

### 3.8 托管模型、托管服务与本地凭证路径

| # | 路径 | 模块 · 入口 | 实际地址 | 访问方式 | 凭证 | 默认状态 | 说明 | 源码依据 |
|---|---|---|---|---|---|---|---|---|
| M1 | 托管模型规划 / 重排序 | `lib/providers.py` · `resolve_runtime` | `generativelanguage.googleapis.com`；`api.openai.com/v1/responses`；`api.x.ai/v1/responses`；`openrouter.ai/api/v1/chat/completions` | 官方 API + API Key | `GOOGLE_API_KEY` / `GEMINI_API_KEY` / `OPENAI_API_KEY` / `XAI_API_KEY` / `OPENROUTER_API_KEY` | **任一 Key 存在即自动**（`LAST30DAYS_REASONING_PROVIDER=auto`） | 发送话题与候选内容的标题、摘要、评论；为 X 搜索配置的 `XAI_API_KEY` 也会触发 | `lib/providers.py:24-34,517-553`；`SECURITY.md:54-58` |
| M2 | 托管研究后端 | `lib/hosted.py` · `submit` | `{LAST30DAYS_API_BASE}/search` | 第三方数据服务（计量服务，代码未指明运营者） | `LAST30DAYS_API_KEY` | Opt-in | 整个研究在远端执行 | `lib/hosted.py:6-29,151-171`；`lib/env.py:1413-1422` |
| M3 | 计量代理模式 | `lib/proxy.py` | `{base}/proxy/{provider}{path}` | 第三方数据服务 | `LAST30DAYS_API_KEY` | Opt-in：`LAST30DAYS_API_MODE=proxy` | 把 ScrapeCreators / xAI / Serper / Parallel 的付费调用转发到托管服务 | `lib/proxy.py:1-19,41-47` |
| M4 | Whisper 转写 | `lib/transcribe.py` | `api.groq.com`；`api.openai.com/v1/audio/transcriptions` | 官方 API + API Key | `GROQ_API_KEY` / `OPENAI_API_KEY` | **未接线**（无调用方） | — | `lib/transcribe.py:56-63,81`；`lib/env.py:2384-2395` |
| M5 | Deepline | `lib/deepline.py` | `code.deepline.com` | 第三方数据服务 | `DEEPLINE_API_KEY` | 仅人物研究意图 | 每次调用付费 | `lib/deepline.py:12` |
| U1 | ScrapeCreators 注册（GitHub 设备码） | `lib/setup_wizard.py` · `run_device_auth`、`fetch_api_key` | `https://api.scrapecreators.com/v1/github/device/{code,token,profile}` | 官方 API + OAuth（由 ScrapeCreators 代理的 GitHub 设备码流程） | 返回 ScrapeCreators `api_key`，以 0600 写入 `.env` | 首次引导中推销（可跳过） | 授权主体是你的 GitHub 账号；GitHub App 的权限范围在仓库内不可见 | `lib/setup_wizard.py:1133,1350-1700,1953-2107` |
| PB1 | HTML 发布 | `lib/html_publish.py` · `publish_html` | `https://api.ht-ml.app/v1/sites` | 第三方数据服务 | 无（可选共享密码） | Opt-in：`--publish-html` | 上传后默认公开 | `lib/html_publish.py:15,133-142` |

---

## 4. 认证方式说明（按 research.md §3.6 分类）

**A. 官方 API + API Key（存在）**

| 平台 | Key 如何获得（代码可见部分） | 是否个人账号 | 费用（代码 / 已核实部分） |
|---|---|---|---|
| X API v2（X5）、xurl（X3） | X 开发者平台的 app-only bearer；需用户自行申请 | 否（app-only） | 按 credit 计量；未核实价格 |
| xAI（X2） | xAI 控制台 | 否 | 付费；未核实价格 |
| Brave / Exa / Serper / Parallel（W1-W4） | 各自官网 | 否 | 付费；免费额度未在代码注明 |
| GitHub（G2） | PAT 或 `gh auth token` | **是**（个人令牌） | 免费 |
| Gemini / OpenAI / xAI / OpenRouter（M1） | 各自官网 | 否 | 付费推理 |
| Perplexity（PX1） | 官网 | 否 | 付费 |

是否需要个人身份认证、是否有调用额度与使用政策：**未确认**（仓库内无此信息，本次未逐一外部核实）。

**B. 官方 API + OAuth（存在 1 处）**

- U1：首次引导中的 ScrapeCreators 注册。授权主体是你的 GitHub 账号，授权对象是 ScrapeCreators 的 GitHub App，结果是拿到一个 ScrapeCreators Key。该 App 请求的 GitHub 权限范围在仓库内不可见（**未确认**）。可在 GitHub 设置中撤销（通用机制，未在本次核实）。
- 项目内**没有** Reddit、X、YouTube 的 OAuth 用户授权流程。

**C. 官方 API + 其他官方认证（存在 2 处）**

- B1 Bluesky：`BSKY_HANDLE` + App Password 换取会话 JWT，只调用 `searchPosts`（只读）。涉及个人账号；代码对"填了主密码"只告警不阻止（`lib/bluesky.py:626-635`）。
- X6 grok CLI：个人 xAI 账号的 OIDC 登录态，opt-in。

**D. 匿名公开访问（默认路径的主体）**

Reddit 站内端点（R2-R4）、Arctic Shift（R6）、搜索引擎结果页（W5、R5）、yt-dlp（Y1-Y4）、TikTok 公开评论接口（K2）、HN 官方 Firebase（H2）、V2EX 官方 API（V2）、dev.to 官方 API（D1）、掘金客户端接口（J1）、Polymarket（P1）。其中 Reddit、掘金、TikTok 评论接口属于**站内未文档化接口**，是否算 research.md §4.2 禁止的"未经授权的私有接口"需要你判定。

**E. 账号密码登录**

仓库内**未发现**任何自动填写账号密码的代码（四组审计一致）。

**F. Cookie / Session（全部为 opt-in 或需手工配置）**

见 §5。

**G. 第三方数据服务的底层方式**

| 服务 | 底层获取方式 | 授权来源 | 是否开源 | 结论 |
|---|---|---|---|---|
| ScrapeCreators | 供应商官网自述 "social media scraping API"（2026-12-06 核实） | 未见平台授权说明 | 否 | 底层为抓取，平台政策风险存在 |
| Arctic Shift | 仓库说明自述"All data is retrieved through the official reddit API"，不含私密与隔离子版（已核实） | 自述经官方 API | 是（公开仓库） | 社区运营的个人项目，API 自述"limited" |
| Algolia HN Search | 仓库内无说明 | 未确认 | 否 | **未确认** |
| SOV2EX | 社区运营的 V2EX 全文索引（代码自述） | 未确认 | 未确认 | **未确认** |
| xquik | 仓库内无说明 | 未确认 | 否 | **未知** |
| Bright Data | 商业数据集 | 未确认 | 否 | **未知** |
| Printing Press 系列 CLI | 外部二进制，仓库内不可见 | — | 未确认 | **未知** |

---

## 5. Cookie、Session、Token 使用情况

**引擎会读取的浏览器 Cookie（共 3 个域）** — `lib/env.py:1354-1375`

| 域 | Cookie 名 | 用途 | 门控 |
|---|---|---|---|
| `.x.com` | `auth_token`、`ct0` | bird 后端 | `FROM_BROWSER=<浏览器/auto/列表>` + `BROWSER_CONSENT`（`lib/env.py:1519-1600`） |
| `.truthsocial.com` | `_session_id` | Truth Social 搜索 | 同上（随 X 的浏览器选择一起被扫描） |
| `.reddit.com` | `reddit_session` | Reddit 登录会话层 | 独立同意：`REDDIT_BROWSER_CONSENT` + `REDDIT_FROM_BROWSER`（`lib/env.py:1448-1471`） |

读取方式：直接读浏览器的 Cookie 数据库（Firefox SQLite；Chromium 系需 macOS Keychain 的 Safe Storage 密钥解密；Safari 二进制文件），`lib/cookie_extract.py`、`lib/chrome_cookies.py`、`lib/safari_cookies.py`。扫描范围可达 11 个浏览器（`lib/env.py:1519-1521`；首次引导同意后的顺序见 `lib/setup_wizard.py:144`）。

**其他会话型凭证（不在浏览器里）**：`TRUTHSOCIAL_TOKEN`（手工提取）；`~/.xurl/auth.yml`；`~/.grok/auth.json`；`gh` CLI 登录态；`brightdata` 与 `trustpilot-pp-cli` 各自的登录文件；小红书中继内部的登录会话。

**全局否决开关（已确认）**：`FROM_BROWSER=off` 或 `BROWSER_CONSENT=false` 阻止全部浏览器 Cookie 读取，包括 agentcookie 边车与 Chrome CDP（`lib/env.py:1425-1445,1524-1536`）；`--no-browser-cookies` 让本次运行完全不读（`last30days.py:5325-5328`）。MCP 服务默认禁用浏览器 Cookie（`mcp/internal/tools/research.go:39`）。

**API Key 的存储与保护**：读取顺序为进程环境变量 → 受信任的项目配置 → `~/.config/last30days/.env` → macOS Keychain（`last30days-<KEY>`）→ `pass`（`last30days/<KEY>`）（`lib/env.py:732-740,490-603`）。引导写入用 0600 并掩码显示（`lib/setup_wizard.py:766-843`）；日志与错误串做脱敏（`lib/auth_safety.py`、`lib/http.py` 的 `_scrub_log_url`）。未发现 Key 被写入报告输出的路径。

---

## 6. 浏览器自动化使用情况

| 路径 | 性质 | 引擎是否自己启动浏览器 | 默认 |
|---|---|---|---|
| Chrome DevTools Protocol 读 Cookie（`lib/chrome_cdp.py:405-420,525-600`） | 连接到已在运行的 Chrome 远程调试端口，调用 `Network.getAllCookies` | 否 | Opt-in：`BROWSER_CONSENT=true` 或 FROM_BROWSER 指定 Chromium 系；且只在 Linux、Mac mini、agentcookie sink 或 `AGENTCOOKIE=on` 的主机上 |
| 登录用 Chrome 启动器（`box_chrome_login.py:1-29,47-50`） | 启动带远程调试端口的临时 Chrome，**由人工**登录 x.com，再经 CDP 读取 Cookie | 是，但需显式 `--exec`，且不在 MacBook 上运行 | 否 |
| Trustpilot CLI（`lib/trustpilot.py:1-19`） | 启动 Chrome 采集 AWS WAF token 并回放约 4 分钟 | 否（在外部 CLI 内部） | Opt-in ×3；有 `LAST30DAYS_TRUSTPILOT_NO_BROWSER` 开关 |
| 小红书中继（`lib/xiaohongshu_api.py:1-6`） | 第三方 `xpzouying/xiaohongshu-mcp`，需已登录会话 | 否（在中继内部） | Opt-in ×2；中继内部机制**未确认** |
| bird 内嵌 JS 自带的 Cookie 读取器 | — | — | 不可达：引擎强制 `BIRD_DISABLE_BROWSER_COOKIES=1`，且依赖未随仓库分发（`lib/bird_x.py:202`） |

仓库内没有 Playwright、Selenium、Puppeteer，也没有 TLS 指纹伪装或验证码求解代码（已确认）。存在浏览器 **UA 伪装**：`http.BROWSER_USER_AGENT`（`lib/http.py:2261-2265`）用于无 Key Reddit、Reddit 会话、Truth Social、无 Key 搜索引擎抓取；YouTube 观看页抓取另有一套（`lib/youtube_yt.py:1140`）。

---

## 7. 第三方服务依赖清单

| 类别 | 服务 |
|---|---|
| 社交数据抓取 API | ScrapeCreators（Reddit 回填、YouTube 回填与评论、TikTok、Instagram、LinkedIn、Threads、Pinterest、Telegram、Meta Ad Library）、xquik、Bright Data、DripStack |
| 存档与索引 | Arctic Shift、Algolia HN Search、SOV2EX |
| 搜索 API | Brave、Exa、Serper、Parallel、Parallel MCP |
| AI 推理 | Gemini、OpenAI、xAI、OpenRouter、Perplexity、Groq（未接线）、Deepline |
| 作者运营的托管服务 | 托管研究后端（M2）、计量代理（M3）、`api.ht-ml.app` 发布 |
| 外部二进制 | yt-dlp、`node`（bird 客户端）、`gh`、`xurl`、`grok`、`brightdata`、`agentcookie`、`box-chrome`、Printing Press 系列 CLI（`digg` / `arxiv` / `techmeme` / `news-rss` / `yahoo-finance` / `trustpilot`）、预编译 `last30days-core`（Rust） |

---

## 8. 费用和额度清单

按 research.md §3.7 区分四个概念：**开源项目本身免费**（本仓库 MIT、运行时零依赖）；**数据访问服务是否免费**；**AI 模型推理是否免费**；**第三方服务的免费额度**。

| 服务 | 用途 | 是否开源 | 是否免费 | 是否需要账号 | 是否需要 API Key | 是否按量收费 | 免费额度 | 默认是否启用 |
|---|---|---|---|---|---|---|---|---|
| 本仓库 | — | 是（MIT） | 是 | 否 | 否 | 否 | — | — |
| Reddit 无 Key 路径 | 帖子、评论 | — | 是 | 否 | 否 | 否 | — | **是** |
| Arctic Shift | 分数、评论树 | 是（公开仓库） | 是 | 否 | 否 | 否 | 无额度说明；会返回 422 "slow down" | **是** |
| Algolia HN Search | HN 搜索与评论 | 否 | 是 | 否 | 否 | 否 | 未确认 | **是** |
| yt-dlp | YouTube 搜索、评论、字幕 | 是 | 是 | 否 | 否 | 否 | — | 安装后**是** |
| ScrapeCreators | 多平台抓取 | 否 | 否 | 是（经 GitHub 设备码） | 是 | 是（credit） | 模块注释写"100 free API calls"；引导文案写"10,000 free calls"；**供应商官网 2026-12-06 显示 100 免费 credits，可领取至多 7,000，入门档 $1.88 / 千次请求** | 否；但保存 Key 后 Reddit / YouTube **自动回填** |
| Bright Data | Amazon | 否 | 否 | 是 | 是 | 是 | 代码称有月度免费 credit | 否 |
| xAI API | X 搜索、重排序 | 否 | 否 | 是 | 是 | 是 | 未核实 | 有 Key 即自动 |
| X API v2 | X 搜索 | 否 | 否 | 是 | 是（bearer） | 是（credit） | 未核实 | 否（opt-in） |
| xurl（X 官方 CLI） | X 搜索 | 未确认 | 是（需免费开发者 App，代码自述） | 是 | 是（bearer） | 否 | — | 安装并配置后自动 |
| xquik | X 搜索 | 否 | 否 | 是 | 是 | 是（有 402 处理） | 未核实 | 有 Key 即自动 |
| xAI Grok CLI | X 搜索 | 未确认 | 否（消耗订阅额度） | 是 | 否 | 随订阅 | — | 否（opt-in） |
| Brave / Exa / Serper / Parallel | 网页搜索 | 否 | 否 | 是 | 是 | 是 | 未核实（Serper 代码提及 free tier） | 有 Key 即自动 |
| Perplexity | 搜索 / 深度研究 | 否 | 否 | 是 | 是 | 是 | 未核实 | 否（opt-in） |
| Gemini / OpenAI / xAI / OpenRouter | 规划、重排序 | 否 | 否 | 是 | 是 | 是 | 未核实 | **任一 Key 存在即自动** |
| Groq Whisper | 转写 | 否 | 否 | 是 | 是 | 是 | 代码称有 free tier | 未接线 |
| 托管研究后端 / 计量代理 | 远端研究、付费调用转发 | 否 | 否 | 是 | 是 | 是（credit） | — | 否（opt-in） |
| `api.ht-ml.app` | 发布 HTML | 未确认 | 未确认 | 否 | 否 | 未确认 | 未确认 | 否（opt-in） |
| Printing Press 系列 CLI | Digg、arXiv、Techmeme、News RSS、股价 | 未确认 | 是 | 否 | 否 | 否 | — | 安装后**是** |

数据采集费用与模型推理费用是两笔独立的支出：前者由 ScrapeCreators / 搜索 API 的 Key 触发，后者由任一 AI 供应商 Key 触发，两者都会在"Key 存在"时自动发生，不需要每次运行确认。

---

## 9. 账号风险分析

| 风险来源 | 涉及凭证 | 默认是否启用 | 风险性质 | 置信度 |
|---|---|---|---|---|
| X bird（X1） | 个人 X 会话 Cookie | 否 | 用个人会话自动化调用私有 GraphQL 接口；被拒后轮换到其他浏览器的会话；可能触发风控、额外验证或账号限制 | 已确认（代码路径）；平台实际处罚力度**未确认** |
| Reddit 登录会话（R1） | 个人 Reddit 会话 Cookie | 否 | 用个人会话做自动化读取；每轮上限 60 次请求（`lib/reddit_session.py:61`） | 同上 |
| Truth Social（T1） | 登录会话 Bearer | Token 存在即是 | 同上，另加伪装 UA 通过 Cloudflare | 同上 |
| 小红书中继（N1） | 中继内的小红书登录态 | 否 | 自动化访问个人账号；机制在仓库之外 | **未确认** |
| grok CLI（X6） | 个人 xAI 账号登录态 | 否 | 消耗订阅额度；以 bypassPermissions 启动子进程（已禁用工具并沙箱化） | 已确认 |
| Bluesky（B1） | 个人账号的 App Password | 凭证存在即是 | 只读搜索；风险较低 | 已确认 |
| GitHub（G2） | 个人令牌或 gh 登录态 | 存在即是 | 官方 API 正常使用；风险低 | 已确认 |
| agentcookie 边车、Chrome CDP | 个人 X 会话 Cookie | 否 | 同 bird | 已确认 |

**在全新克隆、跳过首次引导、不配置任何凭证的情况下，默认启用的路径不涉及任何个人账号**（已确认）。此时不存在账号风险，剩下的是 IP 层面的限流与条款风险。

---

## 10. IP 限流与封锁风险分析

| 路径 | 引擎自带的节流 | 被限后的行为 | 风险判断 | 置信度 |
|---|---|---|---|---|
| Reddit 站内端点（R2-R4） | 全家族共享令牌桶，1 请求/秒、突发 2（`lib/http.py:2442-2444`）；注释写"1 req/sec is slow enough that home IPs survive" | 403 → 该路径跳过 6 小时；429 → 重试 1 次后本轮跳过（`lib/reddit_health.py:51-78`） | **中高**。代码自身的注释表明该路径经常遭遇 403/429；`.json` 端点已于 2026-05-28 起对匿名请求关闭 | 已确认 |
| Arctic Shift（R6） | 批次间隔 0.4 秒，每轮最多 3 批（`lib/reddit_arctic.py:38-40`） | 422 "slow down" → 返回空，不中断 | 低-中 | 已确认 |
| 搜索引擎结果页（W5、R5） | 无显式节流 | 403 / 429 / 挑战页 → 标记该 rung 不可用，换下一个 | 中 | 已确认 |
| YouTube（Y1-Y3） | yt-dlp 并发上限 2 | 检测到 bot-check 或 429 后停止本轮搜索 | **中高**。代码多处讨论 bot-wall、机房 IP 被封，并为此提供 SSH 路由 | 已确认 |
| TikTok 公开评论接口（K2） | 15 秒预算、最多 12 帖 | 失败后回退 ScrapeCreators（若配置） | 中 | 已确认 |
| GitHub 匿名层（G1） | 匿名时结果数上限 10 | 403 → 记为限流 | 低 | 已确认 |
| V2EX 官方 API（V2） | 只对前 3 帖补全 | — | 低（代码注明约 120 请求/小时/IP） | 已确认 |

长时间、多游戏、多轮次的研究会把单次运行可接受的请求量累积成持续负载，**IP 被临时限流是这类工具最现实的运行风险**。research.md §4.2 禁止用代理或换 IP 规避限制，引擎里的 SSH 路由（Y5）与 yt-dlp 代理（`YOUTUBE_PROXY`）应保持关闭。

---

## 11. 各平台的数据获取能力及局限（与游戏研究相关的平台）

**Reddit**

| 能力 | 现状 | 局限 |
|---|---|---|
| 发现帖子 | 站内搜索（全局 + 指定子版）、子版列表（top / hot / new）、网页搜索兜底、Arctic Shift 搜索 | 站内搜索的时间过滤只有 `day / week / month / year / all` 几档，且是以"现在"为终点的滚动窗口，不能锚定到指定结束日期（`lib/reddit.py:856-900`）；每次运行帖子上限 10 / 25 / 50（按深度） |
| 话题过滤 | 标题必须包含话题名；或位于已解析 / 指定的子版且正文包含话题名（`lib/reddit_discover.py:1-21,409`） | **不直接点名游戏的讨论会被丢弃**，与研究目标冲突 |
| 评论 | shreddit 评论端点，每帖最多 12 条热门评论（`lib/reddit_shreddit.py:45`）；Arctic Shift 评论树带 `depth` 字段 | 每轮只补全 6 / 12 / 16 个帖子（`lib/reddit_keyless.py:1197`）；父子回复关系是否完整保留**未确认** |
| 登录会话 | 可做评论搜索、社区搜索（R1） | 需要读取个人 Cookie，与文档默认禁止项冲突 |
| 语言 | 无语言过滤 | 请求头硬编码 `Accept-Language: en-US`（`lib/http.py:2311`） |

**YouTube**

| 能力 | 现状 | 局限 |
|---|---|---|
| 发现视频 | `ytsearch`，按相关度排序，结果数 6 / 8 / 40（`lib/youtube_yt.py:34-38`） | 搜索端没有日期过滤，只在本地按时间窗软过滤（`lib/youtube_yt.py:1019-1022`）；没有频道级、播放列表级枚举 |
| 评论 | 对互动量前 3 的视频取热门顶层评论，正文截断 400 字符（`lib/youtube_yt.py:2256,2392`） | **不取回复**（`max_comments=N,N,0,0`），无回复关系 |
| 字幕 | 人工与自动字幕，每条最多 5000 词 | 默认语言 `en,es,pt`（`LAST30DAYS_YT_SUB_LANGS` 可改）；观看页请求硬编码 `Accept-Language: en-US`（`lib/youtube_yt.py:1277`） |
| 官方 API | 无 | — |

**Hacker News**：官方 Firebase API + Algolia 索引，无 Key、无登录；带日期过滤的故事搜索；评论补全 3 / 5 / 10 帖（`lib/hackernews.py:41-45`）。是项目内合规风险最低的社区源，但游戏讨论量有限。

**GitHub**：官方 REST API；issue / PR 搜索带日期限定；匿名层不补全评论。

**掘金 / V2EX / 小红书**：均为 opt-in。掘金只有顶层评论、无回复关系；V2EX 回复按楼序返回、无投票数；小红书中继只返回笔记与互动数，**不取评论**（`lib/xiaohongshu_api.py:1-6`）。

**存储**：现有 SQLite 只有 `topics`、`research_runs`、`findings`（按 URL 唯一）、`finding_sightings`、`discovery_topics`、`settings` 与一个 FTS5 索引（`store.py:74-250`）。没有帖子、评论、回复关系的表。可复用的是连接、迁移、权限与全文索引这些基础设施，表结构需要新增。

**多语言**：无翻译能力；无多语言查询生成；已有的是中文分词用于相关性打分与去重（`lib/cjk.py`，jieba 可选）。

**时间范围**：`--days` / `--as-of` 可调（默认 30 天，`last30days.py:1023-1043`），但各源支持程度不一：Arctic Shift 支持任意时间范围；Reddit 站内搜索只有粗档位；YouTube 搜索不支持日期过滤。

---

## 12. 保留 / 替换 / 禁用建议

以下是基于审计事实的建议，**最终以你的决定为准**。

### 12.1 逐平台建议

| 平台 / 路径 | 建议 | 理由 |
|---|---|---|
| X bird（X1） | **禁用** | 个人 Cookie + 私有接口 + 会话轮换，命中文档多条默认禁止项 |
| Reddit 登录会话（R1） | **禁用** | 读取个人 Cookie |
| Truth Social（T1） | **禁用** | 登录会话令牌 |
| 小红书中继（N1） | **禁用** | 登录态 + 仓库外的第三方自动化 |
| agentcookie、Chrome CDP、登录用 Chrome 启动器 | **禁用** | 同上 |
| grok CLI（X6） | **禁用** | 个人账号；且以 bypassPermissions 启动子进程 |
| YouTube SSH 路由（Y5）、yt-dlp 代理 | **禁用** | 属于"规避平台限制" |
| 招聘通道（JB1）、专利（PA1）、股价（C5）、StockTwits（S1）、Polymarket（P1） | **禁用** | 与目标无关；招聘通道默认不遵守 robots.txt |
| TikTok、Instagram、LinkedIn、Threads、Pinterest、Telegram、Meta、Amazon、Trustpilot、Perplexity、DripStack | **禁用** | 付费或第三方抓取或浏览器自动化；与目标无关 |
| Digg、Techmeme、News RSS、arXiv CLI（C1-C4） | **不安装** | 仓库外的不透明二进制；与目标无关 |
| Reddit 站内搜索 / 列表 / 评论（R2-R4） | **需要你决策** | 匿名、无账号风险，但属未文档化端点并伪装 UA；Reddit 官方 Wiki 写明"Traffic not using OAuth or login credentials will be blocked"、"NEVER lie about your User-Agent" |
| Arctic Shift（R6） | **保留** | 免费、无 Key、支持长历史范围、数据自述来自官方 API；注意它是社区个人项目且有限流 |
| Reddit 网页搜索兜底（R5）、无 Key 搜索引擎抓取（W5） | **保留，低频使用** | 匿名；被限后自动退避换源 |
| ScrapeCreators（R7、Y6-Y8 及其他） | **默认禁用** | 付费 + 第三方抓取 + 保存 Key 后自动触发 |
| YouTube yt-dlp（Y1-Y4） | **需要你决策** | 无账号风险，但 YouTube 服务条款禁止自动化访问；默认的 android 客户端参数属于绕过 |
| Hacker News（H1、H2） | **保留** | 免费、无登录、官方 API + 第三方索引 |
| GitHub（G1） | **保留（匿名层）** | 官方 API |
| V2EX（V1、V2） | **可选保留** | 无 Key；V2EX 回复走官方公开 API |
| 掘金（J1） | **可选，价值低** | 未文档化的客户端接口；以技术文章为主 |
| X 官方后端（X2、X3、X5） | **可选，默认排除** | 官方 API；但 X 不在文档优先平台内 |
| Bluesky（B1） | **可选** | 官方认证方式、只读 |
| Brave / Exa / Serper / Parallel（W1-W4） | **可选** | 官方 API + Key，符合文档原则；有费用 |
| 托管模型（M1） | **关闭**（`LAST30DAYS_REASONING_PROVIDER=local`） | 自动外发数据并产生推理费用 |
| 托管后端、计量代理、HTML 发布（M2、M3、PB1） | **禁用** | 付费或对外上传 |

### 12.2 建议替换为官方 API 的部分（均为新增，不是项目已有能力）

| 平台 | 官方途径（已核实的部分） | 已核实的约束 | 未核实 |
|---|---|---|---|
| Reddit | Data API，要求 OAuth；免费额度 100 QPM / OAuth client id（Reddit Data API Wiki，页面更新于 2026-05-11） | 必须删除已在 Reddit 上删除的内容；官方"强烈建议"48 小时内清理存储的用户数据；UA 不得造假 | 商业使用条款、Developer Terms 全文 |
| YouTube | Data API v3（Google Cloud 项目 + API Key） | API 客户端"不得直接或间接抓取 YouTube，或获取抓取得来的 YouTube 数据"（Developer Policies III.E.6，2026-11-06 更新）→ **不能与 yt-dlp 或 ScrapeCreators 混用**；非授权数据存储不超过 30 天（III.E.4.d）；对聚合与派生指标有限制（III.E.2、III.E.4.h） | 配额数值、评论接口细节、字幕接口的授权要求 |
| Steam | Steamworks Web API（`api.steampowered.com`），含公开方法与需 Key 的方法（官方文档已核实） | 旧的 store `appreviews` 端点在官方文档中已标记弃用，建议改用 `IUserReviewsService#GetAppReviews` | 新评论接口的参数与是否需要 Key；社区讨论区有无官方接口 |

这些约束不是法律意见，只是已核实的条款原文要点，需要你来判断是否接受。

### 12.3 零付费、零 Cookie 的运行配置（示例）

以下全部是源码中真实存在的配置项（research.md §6.2），**不是新功能**。即使采用"新增薄层"的方案，也建议以此为基线。

```sh
# 进程环境变量或 ~/.config/last30days/.env
FROM_BROWSER=off                      # 全局否决浏览器 Cookie 读取          lib/env.py:1436-1437,1531-1532
BROWSER_CONSENT=false                 # 同上的第二道保险                    lib/env.py:1524-1536
LAST30DAYS_REASONING_PROVIDER=local   # 关闭托管模型规划与重排序            lib/providers.py:519-527
LAST30DAYS_YOUTUBE_BACKEND=yt-dlp     # YouTube 不走 ScrapeCreators         lib/env.py:2338-2347
EXCLUDE_SOURCES=x,tiktok,instagram,linkedin,threads,pinterest,telegram,meta_ads,amazon,trustpilot,perplexity,dripstack,polymarket,digg,arxiv,techmeme,news_rss,yahoo_finance,jobs,patents,stocktwits
```

同时：不设置 `SCRAPECREATORS_API_KEY`、`XAI_API_KEY`、`XQUIK_API_KEY`、`X_BEARER_TOKEN`、`AUTH_TOKEN`、`CT0`、`BSKY_HANDLE`、`TRUTHSOCIAL_TOKEN`、`REDDIT_BROWSER_CONSENT`、`AGENTCOOKIE`、`LAST30DAYS_YOUTUBE_SSH_HOST`；不运行 `setup`（或运行时选择 Skip）。

仅设置 `EXCLUDE_SOURCES` 不足以阻止付费回填：Reddit 的 ScrapeCreators 回填只取决于 Key 是否存在与免费结果数量（`lib/pipeline.py:8564-8595`），所以**不保存 ScrapeCreators Key 才是可靠的开关**。

---

## 13. 对 research.md 的分析

### 13.1 文档与项目事实不符之处

| 文档表述 | 项目事实 |
|---|---|
| 5.2 把 Steam、Bilibili、NGA、贴吧、其乐、3DM、小黑盒、TapTap、机核列为候选平台，5.1 期望"搜索公开社区" | 9 个平台在源码中不存在；阶段一无法对它们给出任何访问方式结论 |
| 5.5 "优先复用原项目已有的 SQLite…如果原有结构可以扩展" | 现有表只到"按 URL 的条目"一层，没有帖子、评论、回复关系；可复用的是基础设施而非表结构 |
| 5.8 要求 30 天 / 90 天 / 一年 / 更长 | 引擎窗口可调（默认 30 天），但各源支持程度差异很大（见 §11） |
| 5.3 多语言搜索 | 项目没有任何翻译或多语言查询生成能力；有硬编码的英文倾向 |
| 4.2 "官方公开 API + API Key：原则上允许" | 两个优先平台在项目内都没有官方 API 路径（见 §1 第 2 条） |
| 3.6-F 要求调查第三方服务的底层方式 | ScrapeCreators 自述为抓取 API；其余多数在仓库内不可见（见 §4-G） |

### 13.2 文档自身需要补充的规则

1. **平台条款约束**。文档只区分"认证方式"，没有区分"条款是否允许长期保存证据"。已核实的 Reddit 与 YouTube 条款与 5.4 / 5.5 / 5.10 的"原始证据长期保存、持续研究"存在张力。建议增加：每个平台的留存期限、删除同步机制、存储的是全文还是引用片段。
2. **"匿名公开访问"需要细分**。官方公开 API、站内未文档化接口、搜索引擎结果页抓取、第三方提取器，这四类的合规风险依次升高，文档目前把它们归为一类。
3. **账号风险与 IP / 条款风险要分开评估**。不读 Cookie 之后账号风险基本消除，剩下的是 IP 限流和条款风险，文档的矩阵只有"账号风险"一列。
4. **费用需要区分"数据采集"与"模型推理"**。文档 4.3 已提到，但项目里两者的自动触发条件不同（见 §8 末段），建议在接入决策里分别列出开关。

### 13.3 流程上的建议：在阶段二之前补一个"阶段 1.5"

research.md 的两阶段设计假设"阶段一查清所有平台的访问方式"，但阶段一只能回答原项目已有的平台。缺失的 9 个平台是阶段二工作量和合规风险的大头，目前完全未知。建议在批准阶段二范围之前，对它们做一轮同样口径的接入可行性调查，每个平台产出：是否存在官方 API、是否需要登录、匿名访问的可行性、反爬强度、能否取到评论与回复、条款要点。

---

## 14. 未确认事项清单

1. 9 个缺失平台（Steam 社区讨论区、Bilibili、NGA、贴吧、其乐、3DM、小黑盒、TapTap、机核）的接入方式——本次未调查。
2. Printing Press 系列 CLI（`digg-pp-cli` 等）、`xurl`、`grok`、`brightdata`、`trustpilot-pp-cli`、`agentcookie` 的内部网络行为——外部二进制，仓库内不可见。
3. ScrapeCreators 注册所用 GitHub App 的权限范围。
4. Algolia HN Search 是否为 HN 官方认可的数据途径；SOV2EX 的运营方与数据来源。
5. 各付费服务的具体价格与免费额度（除 ScrapeCreators 官网当日页面外均未核实）。
6. X API、GitHub、Bluesky 等官方 API 的最新条款与限额数值。
7. Arctic Shift 评论树是否完整保留父子关系。
8. Reddit、YouTube、X 等平台对自动化访问的实际处罚力度——代码只能说明作者观察到的 403 / 429 现象。
9. `lib/transcribe.py` 与 `lib/web_fetch_keyless.py` 是否属于死代码（未找到生产调用方）。
10. `mcp/internal/engine/vendored/` 内嵌的引擎副本是否与 `skills/last30days/scripts/lib/` 逐字节一致（该目录被 gitignore，本次未比对）。

---

## 15. 源码依据索引

| 文件 | 与本审计相关的职责 |
|---|---|
| `last30days.py` | CLI 入口；`--no-browser-cookies`、`--days`、`--search` 等参数；Cookie 模式判定（5325-5328） |
| `lib/pipeline.py` | 源调度核心：`available_sources`（852-1067）、各源分支（8340-9500）、付费回填（8474-8686）、公司形态话题的自动通道（3043-3098） |
| `lib/env.py` | 配置分层（732-740）、Keychain / pass（490-603）、X 后端顺序（1871-1887）、Cookie 域与同意门控（1354-1755）、各源可用性判定（2266-2840） |
| `lib/http.py` | 统一请求层：默认 UA（155）、浏览器 UA（2261-2265）、`get_text`（2268-2347）、Reddit 限流器（2442-2473）、Reddit 会话请求（2776-2826）、ScrapeCreators 头（2829-2834） |
| `lib/reddit_*.py` | Reddit 的 11 条访问路径（见 §3.1） |
| `lib/youtube_yt.py` | yt-dlp 命令构造、SSH 路由、player client、ScrapeCreators 回填 |
| `lib/bird_x.py`、`lib/x_*.py`、`lib/xai_x.py`、`lib/xquik.py`、`lib/grok_x.py` | X 的 6 个后端 |
| `lib/cookie_extract.py`、`lib/chrome_cookies.py`、`lib/safari_cookies.py`、`lib/chrome_cdp.py`、`lib/agentcookie.py`、`box_chrome_login.py` | Cookie 与浏览器相关路径 |
| `lib/setup_wizard.py` | 首次引导：Cookie 扫描、自动安装、ScrapeCreators 注册、Key 写入 |
| `lib/providers.py`、`lib/proxy.py`、`lib/hosted.py` | 托管模型与托管服务 |
| `lib/web_search_keyless.py`、`lib/grounding.py`、`lib/backends.py` | 网页搜索层与后端顺序 |
| `lib/juejin.py`、`lib/v2ex.py`、`lib/xiaohongshu_api.py`、`lib/cjk.py` | 中文源与中文分词 |
| `store.py`、`lib/library_index.py` | SQLite 结构 |
| `skills/last30days/SKILL.md`、`SECURITY.md` | 项目的自述，仅用于与源码交叉比对 |
| `mcp/`、`rust/` | Go MCP 服务只调用 python3，无独立网络路径，默认禁用浏览器 Cookie；Rust crate 无网络代码 |

外部核实来源：Reddit Data API Wiki（support.reddithelp.com，文章 16160319875092）；YouTube Terms of Service（youtube.com/t/terms）；YouTube API Services Developer Policies（developers.google.com/youtube/terms/developer-policies）；Steamworks Web API Overview 与 User Reviews 文档（partner.steamgames.com）；scrapecreators.com；github.com/ArthurHeitmann/arctic_shift。

---

## 16. 停止声明

阶段一到此结束。按照 research.md §3.9 与 §八，在你明确同意之前不会开始阶段二，也不会修改项目代码、新增 Skill、适配器或数据源。

### 16.1 决策记录（2026-12-06）

用户回复"按推荐批准"，以下 7 项按推荐方案生效，作为后续工作的前提：

| # | 决策项 | 生效方案 |
|---|---|---|
| 1 | Reddit | 官方 Data API 为主路径；Arctic Shift 保留做长历史与兜底；关闭站内匿名端点、ScrapeCreators 回填、登录会话 |
| 2 | YouTube | 只用官方 Data API v3（搜索、评论、回复）；不用 yt-dlp、ScrapeCreators、SSH 与代理路由 |
| 3 | 付费第三方服务 | 一律不允许，包括托管模型重排序；发现链接改用宿主自带的网页搜索 |
| 4 | 改造方式 | 增量薄层：新增独立的游戏研究 Skill 与证据库，以库方式引用引擎模块；现有 Skill 的核心文件不改 |
| 5 | 阶段 1.5 | 在确认阶段二范围之前，先完成缺失平台的接入可行性调查 |
| 6 | 证据留存 | 最小原文 + 定期同步（不超过 30 天），删除已消失的内容 |
| 7 | 逐平台 | 保留 Arctic Shift、Hacker News、GitHub、V2EX（可选）；新增 Reddit、YouTube、Steam 官方接口；其余禁用 |

阶段二尚未获得开始许可。按决策 5，先完成阶段 1.5（§17），再由用户确认阶段二的具体范围。

**2026-12-06 阶段 1.5 完成后的修订提示**：决策 1（Reddit 改用官方 Data API）的前提不成立，决策 7 中"保留 Arctic Shift"与 Reddit 的公开政策冲突。两项需要用户重新决定，其余决策不受影响。详见 §17.13。

---

## 17. 阶段 1.5：缺失平台的接入可行性调查

### 17.0 方法与请求范围

- 只读调查，不写代码。以官方文档与条款为主要依据。
- 匿名验证使用 curl，UA 如实标注为 `phase15-access-audit/0.1 (one-off anonymous feasibility check)`；不带 Cookie、不重试、不伪装浏览器、不构造签名或风控参数；被拒即记录并停止，不尝试绕过。
- 响应中若含用户内容，只记录字段结构、数量和状态码，不记录任何评论原文、用户名或个人链接。
- 可信度标记与 §0 相同。
- 各平台的实际请求次数写在各自卡片里。原计划每个平台不超过 4 次验证请求；实际执行中读取官方文档与 robots.txt 的请求一并计入并如实列出。
- 执行说明：六条调查线并行时触发了模型接口的账户速率限制，Steam 一条线改由我自行完成，其乐一条线恢复后完成。
- 证据来源的局限：不少条款页和 robots.txt 因平台拦截或前端渲染而读不到现行版本，取自网页存档（Wayback Machine）的带日期快照。这类证据在卡片中标为"存档"并注明日期，不等于现行原文。

### 17.1 结论总表

结论分为三档：**可接入**；**有条件**（有可行途径，但附带明确限制）；**暂不接入**。另有两种特殊标记：**不成立**（途径存在但规则不允许本工具使用）、**与公开政策冲突**。

| 平台 | 数据 | 结论 | 关键依据 | 详见 |
|---|---|---|---|---|
| Steam | 用户评价 | **可接入** | 官方接口，无需 Key，支持日期与语言过滤 | §17.2 |
| Steam | 新闻、应用信息 | **可接入** | 官方接口；应用清单需要普通 Key | §17.2 |
| Steam | 社区讨论帖 | 暂不接入 | 没有官方接口；订阅协议对自动化交互有宽泛的禁止条款 | §17.2 |
| Reddit | 自动化采集（官方 Data API） | **不成立** | 政策明文禁止把 RFR 之外获取的数据用于研究 | §17.11 |
| Reddit | Reddit for Researchers | 仅学术资格可行 | 需要高校隶属关系与伦理审查；数据延迟 6 个月 | §17.11 |
| Reddit | 第三方存档（Arctic Shift） | **与公开政策冲突** | Reddit 把未经授权的第三方工具用于研究定为违规 | §17.11 |
| Reddit | 人工阅读并手工录入 | 可行 | 政策约束的是 API 与自动化工具 | §17.11 |
| YouTube | 评论、回复、元数据 | **可接入** | 官方 Data API v3；搜索每天 100 次 | §17.12 |
| YouTube | 字幕 | 官方接口不可得 | 下载字幕需要该视频的编辑权限 | §17.12 |
| Bilibili | 评论、搜索 | 暂不接入 | 匿名请求被风控拦截；没有官方接口 | §17.3 |
| Bilibili | 视频元数据 | 有条件，价值有限 | 未公开承诺的内部接口 | §17.3 |
| NGA | 全部 | 暂不接入 | 匿名请求 403；没有官方接口 | §17.4 |
| 百度贴吧 | 全部 | 暂不接入 | 验证墙；条款明文禁止用程序自动获取 | §17.5 |
| 其乐 | 帖子与回复 | **有条件可接入** | 匿名网页可读；需低频并遵守 robots 与署名条款 | §17.6 |
| TapTap | 评价 | 有条件，局限较大 | 匿名网页可读；翻页未确认；协议保留权利 | §17.7 |
| TapTap | 社区帖 | 暂不接入 | robots 禁止；没有官方接口 | §17.7 |
| 小黑盒 | 全部 | 暂不接入 | 网页端匿名读不到内容；没有官方接口 | §17.8 |
| 3DM | 论坛与评论 | 暂不接入 | JS Cookie 挑战；协议禁止机器人复制内容 | §17.9 |
| 3DM | 文章正文 | 有条件，相关性低 | 匿名可读；协议的限制同样适用 | §17.9 |
| 机核 | 讨论与评论 | 暂不接入 | 客户端渲染，依赖无文档接口 | §17.10 |
| 机核 | 正文、官方 RSS | 有条件，编辑部内容 | 匿名可读；页脚有官方 RSS | §17.10 |

能自动采集的玩家讨论只有四处：Steam 评价、YouTube 评论，以及附带条件的其乐帖子与 TapTap 评价。国内八个候选平台里，六个的讨论内容暂不接入。对已批准决策的影响见 §17.13，阶段二的范围建议见 §18。

### 17.2 Steam

**与游戏研究相关的数据**：用户评价（文本、语言、是否推荐、写作时的游戏时长、"有用"票数、时间戳、开发者回复）；应用信息（名称、开发商、发行日期、类型、支持语言、评价总数）；官方新闻与更新公告；社区讨论帖与回复。

**官方 API**（已确认，本人读取文档原文）

| 数据 | 接口 | 是否需要 Key | 要点 |
|---|---|---|---|
| 用户评价 | `GET https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/` | 不需要 | 文档："This method does not require a key, and anonymous responses may be cached for up to 10 minutes. Calls without a key associated with the app share a lower rate limit; a rate-limited call returns HTTP 429." 支持按日期区间（`date_range_start` 与 `date_range_end`，需同时给出）、语言列表（`languages`）、好评 / 差评、购买类型、游戏时长区间过滤；游标分页，每页最多 100 条；返回 `total_matching`。它取代了已弃用的 `store.steampowered.com/appreviews/<appid>?json=1`。 |
| 新闻 | `GET https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/` | 不需要 | 参数 `appid`、`count`、`maxlength`、`enddate`、`feeds` |
| 应用清单 | `GET https://partner.steam-api.com/IStoreService/GetAppList/v1/` | 需要普通 Key | 文档："The standard user keys are available to everyone, all that is required is a Steam account and the domain name that will be associated with this key. You will also need to agree to the Steam Web API Terms of Use." |
| 应用详情（商店） | `https://store.steampowered.com/api/appdetails` | 不需要 | 实测可用，但我读到的 Steamworks 文档中没有它的记载，按"官方主机上的未文档化接口"看待 |
| 社区讨论 | 无 | — | `ISteamCommunity` 接口"Provides restricted access to Steam Community features"，只有需要发行商 Key 的 `ReportAbuse` |

文档来源：[IUserReviewsService](https://partner.steamgames.com/doc/webapi/IUserReviewsService)、[ISteamNews](https://partner.steamgames.com/doc/webapi/ISteamNews)、[IStoreService](https://partner.steamgames.com/doc/webapi/IStoreService)、[Authentication using Web API Keys](https://partner.steamgames.com/doc/webapi_overview/auth)、[ISteamCommunity](https://partner.steamgames.com/doc/webapi/ISteamCommunity)。

评价接口每条记录的字段：`recommendationid`、`author`（含 `steamid`、`playtime_at_review`、`playtime_forever`、`last_played`）、`language`、`review`、`timestamp_created`、`timestamp_updated`、`voted_up`、`votes_up`、`votes_funny`、`weighted_vote_score`、`comment_count`、`steam_purchase`、`received_for_free`、`written_during_early_access`、`developer_response`、`refunded`、`hardware`。其中 `author.steamid` 是个人标识，工具不应保存。

**官方条款**（已确认）

- Steam Web API Terms of Use（[steamcommunity.com/dev/apiterms](https://steamcommunity.com/dev/apiterms)，"Last updated July 2010"）：
  - "Valve makes the Steam Web API available free"
  - "You are limited to one hundred thousand (100,000) calls to the Steam Web API per day."
  - "You agree to keep your Steam Web API key confidential"
  - "You may not use the Steam Web API or Steam Data in any way that violates the Steam Subscriber Agreement."
  - "You may not use the Steam Web API or Steam Data for unsolicited marketing communications."
  - 许可范围是 "distribute Steam Data to end users for their personal use via your Application"。
- Steam Subscriber Agreement（[store.steampowered.com/subscriber_agreement/english/](https://store.steampowered.com/subscriber_agreement/english/)，"last updated on September 10, 2026"）§4.C："You may not use any form of scripts, bots, macros, or other non-human-controlled systems ("Automation") to interact with Content and Services on Steam in any manner…"。列举的例子集中在账号注册、战绩造假、奖励获取与举报，但总括性表述很宽。
- 条款没有针对研究用途的留存期限规定；我没有读到禁止保存评价文本的条款。

**匿名验证**（2026-12-06，本机网络，UA 如实标注）

| 请求 | 结果 |
|---|---|
| 新闻 `GetNewsForApp/v2/?appid=413150&count=1` | 200，返回 1 条，字段含 `title`、`contents`、`date`、`url`、`feedlabel` |
| 评价 `GetAppReviews/v1/?appid=413150&json=1&filter=recent&language=all&purchase_type=all&num_per_page=5` | 200，返回 5 条，以及 `cursor`、`total_matching`、`query_summary`（`total_reviews` 为 398,634）。旧式查询参数仍被接受；文档建议改用 `input_json` |
| 应用详情 `store.steampowered.com/api/appdetails?appids=413150` | 200，`success: true`，含名称、开发商、发行日期、`recommendations.total` |
| 社区讨论列表 `steamcommunity.com/app/413150/discussions/` | 200，服务端渲染出 15 个帖子标题和分页控件，未见登录墙 |

Steam 实际请求：8 次接口验证（被中断的子代理 4 次，结果丢失；我重做 4 次）+ 11 个官方文档或条款页面 + 3 个 robots.txt，共 22 次。

**评论与回复结构**：评价是扁平列表，每条带 `comment_count`，但评价下方的评论我没有读到官方获取途径（未确认）。社区讨论帖没有官方接口。

**时间范围**：评价支持日期区间；`filter=Recent` 或 `Updated` 配合游标可以翻完全部评价（文档："Use this interface to get a dump of the reviews on an application"）。以星露谷物语为例，全量约 40 万条，每页 100 条，即约 4,000 次请求；按日期和语言过滤后会少得多。新闻用 `enddate` 向前翻。

**robots.txt**：`steamcommunity.com` 只禁止 `/actions/`、`/linkfilter/`、`/tradeoffer/`、`/trade/`、`/email/`，讨论区未被禁止；`store.steampowered.com` 只禁止 `/share/`、`/widget/` 等少数路径；`api.steampowered.com` 为 `Disallow: /`（对爬虫的整体声明，文档中的公开接口是面向应用调用的）。

**语言**：官方语言表中简体中文为 `schinese`（Web API 语言码 `zh-CN`），繁体中文为 `tchinese`（`zh-TW`）（[Languages Supported on Steam](https://partner.steamgames.com/doc/store/localization/languages)）。评价接口的 `languages` 参数该用哪一列，文档表述有歧义，需实测。

**结论**

| 数据 | 结论 | 理由 |
|---|---|---|
| 用户评价 | **可接入** | 官方、免费、无需 Key；字段满足研究需要（时长、语言、时间、投票） |
| 新闻、应用信息 | **可接入** | 同上；应用清单需要普通 Key（要一个 Steam 账号并同意 API 条款） |
| 社区讨论帖 | **暂不接入** | 没有官方读取接口；订阅协议对自动化访问有宽泛的禁止条款。除非获得 Valve 许可，或由研究者人工阅读 |

**未确认**

- 匿名调用的具体速率上限（文档只说较低，超限返回 429）。
- 评价下方评论的获取方式。
- `appdetails` 是否属于官方支持的接口。
- 研究用途是否落在条款所说的 "personal use" 之内，需要你根据自己的研究性质判断。

### 17.3 Bilibili

**与游戏研究相关的数据**：视频评论与楼中楼回复（核心）；视频元数据（标题、分区、发布时间、播放与评论计数）；动态与专栏（未实测）。

**官方 API**（部分确认）

- 哔哩哔哩开放平台（openhome.bilibili.com）提供账号授权、用户管理、稿件管理、数据开放、直播等能力。"查询单一视频稿件详情"需要申请权限并经用户授权，只对授权用户自己的稿件有效。
- 入驻主体：文档显示仅限企业，需要营业执照等资质，未开放个人开发者。
- 结论：没有面向第三方读取任意公开视频的评论、回复或搜索的官方接口。依据是官方文档的模块清单里没有这类能力；文档页为前端渲染，正文未能直读。

**匿名验证**（2026-12-06，子代理执行，4 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| `www.bilibili.com/v/popular/rank/all` | 200，约 4.9KB 的单页应用外壳，视频数据由客户端渲染 |
| `api.bilibili.com/x/web-interface/view?bvid=…` | 200，`code` 0，返回视频元数据（`title`、`pubdate`、`stat.reply` 等） |
| `api.bilibili.com/x/v2/reply/main?oid=…&type=1&mode=3`（评论） | 200，但 `code` 为 -352，数据为空：被风控拦截。按规则停止，不绕过 |
| `www.bilibili.com/video/BV…` | 301 跳到加尾斜杠的同一地址（地址规格化，不是登录墙）；请求预算用尽，未能检查最终页面 |

我另外发了 2 次请求核对用户协议原文（现行页 1 次、网页存档 1 次），都只拿到前端外壳，没有正文。Bilibili 实际请求共 6 次。

**评论与回复结构**（部分确认，依据社区整理的非官方文档）：评论与楼中楼是两个接口，用游标分页；条目带 `rpid`、`parent`、`root`、`like`、`ctime` 等字段，父子关系可以表达。现行 Web 接口要求 WBI 签名。

**时间范围**：官方没有按日期过滤的接口；评论只能用游标向前翻。

**条款**（部分确认，未能直读原文）：《哔哩哔哩弹幕网用户使用协议》（bilibili.com/protocal/licence.html）据多方引用含如下条款："未经哔哩哔哩事先明确书面许可，以任何方式（包括但不限于机器人软件、蜘蛛软件、爬虫软件等任何自动程序、脚本、软件）和任何理由自行或委托他人、协助他人获取"平台数据。建议你在浏览器里打开该页核对。

**robots.txt**（已确认，子代理读取）：`www.bilibili.com` 未禁止 `/video/`，只禁止 `/medialist/detail/` 和若干语言路径；`api.bilibili.com` 的 robots.txt 未能读取。

**风控**（仅描述）：Web 端接口普遍要求 WBI 签名与 buvid 类 Cookie，缺失时返回 -352 或 -412。构造签名、获取 Cookie、伪装浏览器都在禁用范围内。

**结论**

| 数据 | 结论 | 理由 |
|---|---|---|
| 视频评论与楼中楼 | **暂不接入** | 匿名请求被风控拦截；可行的路径都要签名或 Cookie；没有官方接口 |
| 视频搜索 | **暂不接入** | 没有官方接口；Web 搜索需要签名与 Cookie |
| 动态、专栏 | **暂不接入** | 没有官方接口，Web 端点同受风控（未实测） |
| 视频元数据 | **有条件，但价值有限** | 匿名接口实测可用，但它是未公开承诺的内部接口，且用户协议有反爬条款；没有评论的话，元数据对研究帮助不大 |

**未确认**：开放平台的配额与收费；用户协议与隐私政策原文；视频页在未登录浏览器里评论是否可见、登录弹窗能否关闭；楼中楼的展开上限。

### 17.4 NGA（bbs.nga.cn）

**与游戏研究相关的数据**：按游戏划分的版面（门户可见游戏综合、主机电竞、手机游戏、玩家生活等分组）与主题帖；主题页按楼层组织，带引用与分页。

**官方 API**：没有发现面向第三方的接口或开发者计划。官方客户端使用的接口是私有的，需要登录 Cookie 与签名（依据第三方逆向文档的说明），属于禁用范围。维基百科记载 NGA 曾以知识产权为由要求第三方客户端下架（部分确认）。

**匿名验证**（子代理执行，3 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| `bbs.nga.cn/`（论坛首页） | 403，页面标题"访客不能直接访问"，提示"你可能需要 [登录] 后访问"；按规则停止探测该主机 |
| `nga.cn/`（门户） | 200，可见频道列表与指向论坛的热帖链接 |
| `ngabbs.com/misc/legal/1/agreement.html` | 200，用户协议原文 |

非浏览器 UA 被拒不等于浏览器游客被拒。二手信息显示浏览器游客可以浏览大部分帖子，部分旧帖或版面需要登录（部分确认）。

**结构**（依据 2023-04 的网页存档）：主题页每页 20 楼，正文含引用标记，分页形如 `read.php?tid=…&page=N`。

**时间范围**：主题内可翻页；版面能回溯多深、游客能否搜索，未确认。

**条款**（[《NGA玩家社区网络服务使用协议》](https://ngabbs.com/misc/legal/1/agreement.html)，现行版已确认，2022-12-16 更新）：运营者为北京月神之箭网络科技有限公司。全文没有针对爬虫或机器人的专门条款，只有"不得利用NGA玩家社区网络服务系统进行任何不利于NGA玩家社区的行为"这类兜底条款。

**robots.txt**：现行版本未能读取（该主机已停止探测）；2023-01 的存档是 PHPWind 默认规则，未禁止主题页与版面页（部分确认）。

**风控**（仅描述）：对无会话的非浏览器请求直接返回 403。

**结论**

| 数据 | 结论 | 理由 |
|---|---|---|
| 主题列表、楼层、引用 | **暂不接入** | 没有官方接口；匿名脚本请求被 403 拒绝，而可行的做法都需要登录、Cookie 或伪装浏览器 |
| 人工阅读 | 可行 | 浏览器游客可读大部分内容，适合人工浏览并手工录入证据 |

**未确认**：生活模拟类游戏版面的名称；版面翻页深度；游客搜索；现行 robots.txt；协议是否有更新版本。NGA 实际请求 3 次。

### 17.5 百度贴吧

**与游戏研究相关的数据**：每款游戏一个"吧"；主题帖（`/p/<tid>`）按楼层组织，带楼中楼（用 `pid`、`cid` 定位）、回复总数与页数。

**官方 API**：没有发现可申请的读取接口。原贴吧开放平台的域名在 2019 年的存档里已经变成小程序平台。

**匿名验证**（子代理执行，1 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| `tieba.baidu.com/f?kw=星露谷物语` | 403，页面标题"百度安全验证"（验证码页）；按规则停止探测该主机 |

非浏览器 UA 被拒不等于浏览器游客被拒。媒体在 2022 年的实测报道（部分确认）称，整改后移动网页可以直接查看全文和全部评论。

**结构**（依据 2025-09 的网页存档）：主题标题与楼层由服务端渲染，带楼中楼标记和"N 回复贴，共 M 页"的计数。大帖的可见楼数上限、楼中楼展开上限未确认。

**条款**（均为存档版本，部分确认）：百度《知识产权声明》（2020-01 存档）："未经百度许可，任何人不得擅自…使用，或通过非常规方式…影响百度的正常服务，**任何人不得擅自以软件程序自动获得百度数据**。"同一声明要求所获资料"均不得用于商业目的"。《百度贴吧协议》（2016-06 存档）禁止爆吧软件，用户内容的授权对象是百度。

**robots.txt**（2024-01 存档，部分确认）：只对具名搜索引擎列了规则，没有 `User-agent: *` 段。

**风控**（仅描述）：对匿名无会话的请求返回 403 与验证码页。

**结论**

| 数据 | 结论 | 理由 |
|---|---|---|
| 吧列表、主题、楼中楼 | **暂不接入** | 没有官方接口；匿名请求被验证墙拦截；百度的知识产权声明明文禁止用软件程序自动获取百度数据 |
| 人工阅读 | 可行 | 游客在浏览器里可以阅读，适合人工浏览并手工录入证据 |

**未确认**：目标游戏的吧名与规模；大帖的结构上限；游客搜索；历史翻页深度；现行 robots.txt 与协议原文。贴吧实际请求 1 次。

### 17.6 其乐 Keylol

**与游戏研究相关的数据**：以 Steam 游戏为中心的中文论坛（Discuz! X3）。首页可见评测、交易、综合讨论（含按游戏的分类）等版块，玩家讨论集中在综合讨论与各游戏分类。

**官方 API**：没有发现面向第三方的读取接口。robots.txt 禁止 `/api/` 与 `/api.php`。首页有 RSS 入口链接（`mod=rss`），内容未抓取。

**匿名验证**（子代理执行，4 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| `forum.php`（首页） | 200 |
| 版块页 `/f251-1`（综合讨论） | 200，约 115KB |
| 帖子页 `/t46755-1-1` | 200，约 69KB |
| `robots.txt` | 200 |

游客可以读到版块列表与帖子正文，全程没有验证码或挑战。其乐实际请求 4 次，全部由第一次运行（后被限流中断）发出；恢复后没有再请求。

**结构**：帖子按楼层组织，带发表时间、引用块和快速回复；版块页每页约 47 个主题，带回复数与查看数。地址形如 `/f<fid>-<页>` 与 `/t<tid>-1-1`。

**时间范围**：综合讨论的分页深达 2000 页，内容可回溯多年。但部分老帖提示"浏览此历史内容请先登录和绑定Steam账号"，这部分游客读不到，按规则放弃。

**条款**（[《其乐(原蒸汽动力)使用条款》](https://keylol.com/t46755-1-1)，站内公告帖，已确认）：转载或引用必须注明网址；作者注明禁止转载的不得转载。未见针对自动采集的专门条款。

**robots.txt**（已确认）：标准 Discuz 规则，禁止 `/api/`、`/search.php` 及若干 `mod=` 入口，未禁止版块页与帖子页，提供 sitemap。

**结论**

| 数据 | 结论 | 理由与条件 |
|---|---|---|
| 帖子与楼层回复 | **有条件可接入** | 匿名网页可读、结构规整、robots 未禁止内容页。条件：低频；遵守 robots；不碰 `/api/` 与 `/search.php`；注明出处并尊重"禁止转载"；遇到验证或封锁即停；需要登录的历史帖不取 |
| 官方 API | 不存在 | — |
| 官方 RSS | 可接入，待确认内容 | 首页有 RSS 入口，输出范围未核实 |

**未确认**：游客能否使用站内搜索；RSS 输出的内容；评测板块的页面结构；历史内容登录限制的具体范围。

### 17.7 TapTap

**与游戏研究相关的数据**：每款游戏的主页、评价列表（评分、正文、评价下的评论）、社区动态。

**官方 API**：开发者文档的检索索引里没有面向第三方读取公开评价或帖子的接口，所有接口都绑定开发者自己的游戏。[《TapTap 平台开发者协议》](https://developer.taptap.cn/docs/agreement/)（2024-05-27 生效）7.3：开发者后台只提供自家游戏的部分数据，"若您需要额外数据，可以书面形式向 TapTap 平台申请，TapTap 视情况决定是否提供"。申请开发者账号需要实名认证。

**匿名验证**（子代理执行，4 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| `robots.txt` | 200 |
| 首页 | 200，但返回阿里云 WAF 的 JS 挑战页（针对非浏览器 UA） |
| 游戏页 `/app/45213` | 200，约 233KB，服务端渲染，含评分与评价总数的聚合数据 |
| 评价页 `/app/45213/review` | 200，约 607KB，评价正文服务端渲染，未见登录墙 |

**结构**：评价页每页 10 条，带评分、作者活跃统计、设备、日期、编辑标记、正文和评价下的评论；有推荐、最新、好评、差评四种排序。翻页是否依赖接口未确认。页面脚本引用的客户端接口位于 `/webapiv2/` 并带 `X-UA` 参数，robots 已禁止，未调用。

**时间范围**：有"最新"排序；可回溯深度未确认。

**条款**（[《TapTap 平台开发者协议》](https://developer.taptap.cn/docs/agreement/)，已确认）：6.3 "产品数据，包括但不限于游戏评论、游戏评分、游戏帖子…均属于用户数据和/或平台运营数据，相关权利属于用户和/或 TapTap 平台所有，若任何第三方擅自以转载、复制等方式使用…TapTap 平台有权以自身名义单独进行维权"。7.4 禁止未经书面同意将这些数据提供给第三方。用户侧的《TapTap 服务协议》未取得。

**robots.txt**（已确认）：禁止 `/post/`（社区帖）、`/webapi/`、`/webapiv2/`、`/ajax/`、`/openapi/` 与搜索；未禁止 `/app/<id>` 及其评价页。

**风控**（仅描述）：首页对非浏览器 UA 返回 WAF 的 JS 挑战；同一 UA 下游戏页与评价页正常返回。

**结论**

| 数据 | 结论 | 理由与条件 |
|---|---|---|
| 评价 | **有条件可接入，局限较大** | 匿名网页可读且字段丰富。但翻页深度未确认（可能只有第一页），首页已有 WAF 挑战且随时可能扩展；协议对评价数据保留了权利，只适合内部研究、注明出处、不再分发原文 |
| 社区动态与帖子 | **暂不接入** | robots 明确禁止 `/post/`；没有官方接口 |
| 官方 API | **暂不接入** | 没有第三方读取接口 |

**未确认**：评价翻页的最大深度与方式；游玩时长字段是否仍展示；WAF 对真实浏览器的行为；用户协议原文。TapTap 实际请求 4 次。

### 17.8 小黑盒

**与游戏研究相关的数据**：社区帖子与评论、游戏圈子。产品以 App 为中心。

**官方 API**：开发者平台（[open.xiaoheihe.cn](https://open.xiaoheihe.cn)）面向模组开发者和游戏开发者，未见读取社区内容的接口。

**匿名验证**（子代理执行，4 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| 首页 | 200，约 3.9KB 的单页应用外壳，没有任何服务端内容 |
| `robots.txt` | 200 |
| 社区帖页 `/community/post/article/86313617` | 302 跳转，没有正文；按规则停止 |
| 官方用户协议页 | 200，约 83KB |

**结构**：网页端为客户端渲染，匿名无法核验帖子、评论与回复的结构。

**条款**（[《小黑盒用户协议及隐私政策》](https://api.xiaoheihe.cn/account/privacy_introduce/?type=1)，已确认原文）：站点内容未经权利人同意不得在其他平台发布或使用，或用于商业目的；"第三方若出于非商业目的，将用户在小黑盒上发表的内容转载在小黑盒之外的地方，应当在作品正文开头的显著位置注明原作者姓名…给出原始链接，注明「发表于小黑盒」，并不得对作品进行修改演绎"。未见针对爬虫或机器人的专门条款。

**robots.txt**（已确认）：`User-agent: *` 禁止 `/admin/` 与 `/app/`，提供 sitemap。

**结论**

| 数据 | 结论 | 理由 |
|---|---|---|
| 帖子、评论、圈子 | **暂不接入** | 网页端匿名读不到内容；没有官方读取接口；唯一的技术路径是需要抓包参数的私有 App 接口，属于禁用范围 |

**未确认**：302 的目标是登录页、验证页还是 App 引导；未登录浏览器能否读到帖子。小黑盒实际请求 4 次。

### 17.9 3DM（www.3dmgame.com / bbs.3dmgame.com）

**与游戏研究相关的数据**：论坛 bbs.3dmgame.com（Discuz! X3）的按游戏专区与综合区；www 站的新闻、攻略、评测，以及文章评论。

**官方 API / RSS**：未发现。首页没有订阅链接（已确认）。第三方项目 RSSHub 有 3dmgame 路由，属于第三方抓取，不在允许范围。

**匿名验证**（子代理执行，4 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| `bbs.3dmgame.com/robots.txt` | 200，但正文是 JS 挑战页：要求写入 Cookie 后重新加载 |
| `bbs.3dmgame.com/` | 200，同一挑战；按规则停止，不再探测该主机 |
| `www.3dmgame.com/robots.txt` | 200，真实内容 |
| `www.3dmgame.com/` | 200，完整首页 HTML（约 441KB） |

**结构**：论坛版块页每页约 70 个主题，地址形如 `forum-{fid}-{页}.html`，帖子形如 `thread-{tid}-{页}-1.html`（依据 2025-01 的网页存档，部分确认）。帖内回复的结构与翻页深度未确认。

**条款**（[《3DM账号协议》](https://my.3dmgame.com/agreement)，2026-06-19 存档，部分确认）："未经三鼎梦公司许可，任何人不得擅自使用（包括但不限于通过任何机器人、蜘蛛等程序或设备监视、复制、传播、展示、镜像、上载、下载"3DM游戏网论坛及相关服务中的内容"）。"

**robots.txt**：www 只禁止 `/runtime/`、`/config/`、`/tests/`、`/vendor/`、`/widgets/`、`/commands/`（已确认）。bbs 的现行 robots.txt 读不到（被挑战）；存档版本是 Discuz 默认规则，未禁止版块与帖子页（部分确认）。

**风控**（仅描述）：bbs 使用 JS Cookie 挑战。脚本化访问必须执行 JS 并保存风控 Cookie 才能取到内容，属于禁用范围。

**结论**

| 数据 | 结论 | 理由 |
|---|---|---|
| 论坛帖子与回复 | **暂不接入** | 脚本访问被 JS Cookie 挑战拦截；取内容必须保存风控 Cookie；协议明文禁止机器人与蜘蛛复制内容；没有官方接口 |
| 文章评论 | **暂不接入** | 匿名可见性与结构未确认；没有接口 |
| 新闻、攻略、评测正文 | **有条件，但与玩家讨论关系不大** | 匿名可读，robots 允许；协议的禁止条款同样适用，只适合低频、少量引用 |

**未确认**：未登录浏览器能否自动通过挑战、游客可读哪些版块；文章评论区未登录是否可见；帖内分页结构；bbs 现行 robots.txt；协议现行版与存档是否一致。

### 17.10 机核 GCORES

**与游戏研究相关的数据**：文章与电台的评论区、社区"热点讨论"（`/discussions`）；编辑部文章与电台本身。

**官方 API / RSS**：没有发现面向第三方的官方 API。页脚有官方 RSS 链接 [gcores.com/rss](https://www.gcores.com/rss)（已确认，现行首页 HTML）；RSS 的内容未抓取。

**匿名验证**（子代理执行，4 次请求，UA 如实标注）

| 请求 | 结果 |
|---|---|
| `/robots.txt` | 200，真实内容 |
| `/` | 200，约 247KB，服务端渲染的文章列表与日期 |
| `/articles/223126` | 200，约 124KB，服务端渲染标题、摘要标签、正文容器与评论区外壳 |
| `/discussions` | 200，但页面里没有任何帖子条目：社区列表由客户端渲染 |

全程没有遇到挑战、验证码或登录墙。

**结构**：文章页的服务端输出里有评论区的排序标签和输入容器，但评论条目不在其中，由客户端加载（无文档的内部 JSON 接口，未调用）。评论条目、嵌套回复、点赞与时间字段均未确认。

**条款**（[《机核用户使用协议》](https://www.gcores.com/terms)，2026-08-12 存档，部分确认）：7.3 禁止未经书面同意在任何平台直接或间接发布、使用、改写或再发行站点内容，或将其用于商业目的；7.6 规定用户发表内容即授予机核免费、不可撤销、无期限的使用许可。存档版协议与隐私政策中未检索到针对爬虫或机器人的明文禁止条款。

**robots.txt**（已确认）：`User-agent: *` 禁止 `/search`、`/signin`、`/account/`、`/privacy` 等路径，未禁止 `/articles`、`/radios`、`/discussions`；对 Sogouspider 整体封禁。

**结论**

| 数据 | 结论 | 理由 |
|---|---|---|
| 社区讨论帖 | **暂不接入** | 匿名 HTTP 只得到空壳，内容依赖无文档的客户端接口 |
| 文章与电台的评论、回复 | **暂不接入** | 服务端输出只有评论区外壳；批量获取需要走无文档接口 |
| 文章与电台正文 | **有条件，属于编辑部内容而非玩家讨论** | 匿名可读、robots 允许；需遵守版权条款，不整篇再发布 |
| 官方 RSS | **可接入，低优先级** | 页脚公开的官方渠道；覆盖范围待确认 |

**未确认**：浏览器里评论区与社区帖是否直接可见、是否嵌套回复；RSS 的条目类型与全文或摘要；协议现行版；部分内容是否会员限定（robots 中出现 `/gpass_policy`、`/subscription_policy`）。

### 17.11 Reddit 官方接口核实（决策 1 的依据）

本节只读取官方文档与政策页面，没有调用 Reddit 的接口。

**认证方式**（已确认，来源为 Reddit 官方存档的 OAuth2 文档，子代理读取）

- 应用级授权用 `grant_type=client_credentials`，适用于 web 应用与 script 类应用，端点 `https://www.reddit.com/api/v1/access_token`，不需要个人账号密码。
- "All bearer tokens expire after 1 hour." 应用级令牌不发放 refresh token，过期后重新申请即可。
- 注册应用需要一个 Reddit 账号。

**现行政策**（已确认，本人读取原文。这一部分改变了决策 1 的前提）

1. [Responsible Builder Policy](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy)（2026-10-05）："Approval is required: You must request access and get explicit approval before accessing any Reddit data through our API, and you must agree to comply with all applicable terms."
2. 同一政策："Any research that uses Reddit data collected outside of the RFR Program is in violation of this policy."
3. 同一政策："Be transparent: You must not misrepresent or mask how or why you are accessing Reddit data." 因此不能把研究工具申报成普通应用来获取批准。
4. [Developer Platform & Accessing Reddit Data](https://support.reddithelp.com/hc/en-us/articles/14945211791892-Developer-Platform-Accessing-Reddit-Data)（2026-05-28）："No. The only official and authorized avenue for performing research using Reddit data is through the Reddit For Researchers (RFR) program. Using developer tools, APIs, or unauthorized third-party tools for academic research is a violation of our policies."
5. 同一页面：商业用途需事先许可并签合同；"Bulk exporting of Reddit data will be significantly limited by default"。
6. 执行手段包括撤销访问令牌、封停应用或账号，以及封停关联的账号、机器人、域名或子版。

**Reddit for Researchers 计划**（[官方说明](https://support.reddithelp.com/hc/en-us/articles/49381918834964-Reddit-for-Researchers-Program)，已确认，本人读取原文，2026-10-05）

- 资格："Researchers and affiliated Principal Investigators (PIs) must be affiliated with an accredited university and submit an application using their official institutional email address." 申请需要研究计划、伦理审查证明（IRB 或同等）和机构担保人。"Access is limited to sponsored academic researchers affiliated with higher education institutions conducting non-commercial research."
- 访问方式是 BigQuery Analytics Hub，不是 REST 接口。
- 数据："Provided datasets will contain historical data over a 5 year period with a six-month delay. The dataset is updated monthly"。包含帖子、评论及父级 ID，所以有回复关系，但有 6 个月延迟，没有最近 30 天或 90 天的数据。
- 留存："Once a project is finished, participants must permanently delete all Reddit data and derivatives"。
- 免费；每次授权不超过 1 年。

**Data API Terms**（[原文](https://www.redditinc.com/policies/data-api-terms)，已确认，本人读取原文，Last Revised 2026-07-20）

- 2.4：许可仅限于 "copy and display the User Content using the Data API solely as necessary to develop, deploy, distribute, and run your App to your App Users"。
- 3.2：不得 "use or retain any User Content, Materials, or data accessed through the Data APIs beyond your approved use case, and you must immediately delete any data not required for it"。
- 3.1："If you are interested in using the Data APIs for commercial purposes, research in excess of rate limits, or for any use that is not expressly permitted under the Data API Terms, then you will need to enter into a separate agreement with Reddit."
- 第 6 条：终止时须删除全部已存储内容，"This includes any data or models that were derived from User Content"。

**接口能力**（已确认，来源 reddit.com/dev/api，子代理读取）

- 搜索 `GET [/r/{subreddit}]/search`：`q`（不超过 512 字符）、`sort`（relevance、hot、top、new、comments）、`t`（hour、day、week、month、year、all）、`limit`（最大 100）、`after`。
- 评论树 `GET [/r/{subreddit}]/comments/{article}`：`depth`、`limit`、`sort`、`showmore`；补抓 `GET /api/morechildren` 一次至多 100 条，且同一时刻只允许一个请求。
- 免费层 100 QPM（§12.2 已核实）。

**结论**

| 途径 | 结论 | 理由 |
|---|---|---|
| 官方 Data API 用于本研究工具 | **不成立** | 需要审批，而 Reddit 政策明文禁止把 RFR 之外获取的 Reddit 数据用于研究，也禁止隐瞒用途 |
| Reddit for Researchers | **仅当你符合学术资格时可行** | 需要高校隶属关系、机构邮箱、伦理审查与机构担保，且是非商业研究；数据延迟 6 个月 |
| 与 Reddit 另签协议 | 理论可行，结果未知 | 针对商业或超出速率限制的研究，需要联系 Reddit |
| Arctic Shift 等第三方存档 | **与 Reddit 的公开政策冲突** | Reddit 把"未经授权的第三方工具"用于研究定为违规。使用它不涉及你的账号，技术上也没有风险，但违反平台公开规则 |
| 人工阅读 | 可行 | 政策约束的是通过 API 和自动化工具的访问；研究者本人在浏览器里阅读、手工录入证据不在此列 |

**未确认**

- Data API 条款（2023 年生效）提到"超出速率限制的研究"需另签协议，字面上没有排除限速内的研究；而 2026 年的两份政策明确把研究导向 RFR。两者如何取舍，只能由 Reddit 在审批时答复。
- Data API 审批的实际通过情况；`timestamp:` 搜索操作符是否可用；搜索接口是否有更低的独立限额。

### 17.12 YouTube 官方接口核实（决策 2 的依据）

本节只读取官方文档，没有调用 YouTube 的接口。

**配额**（[官方页面](https://developers.google.com/youtube/data/determine_quota_cost)，已确认，本人读取原文，页面更新于 2026-12-03）

- "Projects that enable the YouTube Data API have a default quota allocation of 100 search.list calls, 100 videos.insert calls, and 10,000 units per day combined for all other endpoints."
- "The search.list and videos.insert methods have their own quota buckets. Each of these methods has a default daily limit of 100 per day. The quota cost is 1 per call." 搜索结果翻页时，每一页各算一次。
- 成本表：`videos.list` 1、`commentThreads.list` 1、`comments.list` 1、`captions.list` 50、`captions.download` 200。
- "Daily quotas reset at midnight Pacific Time (PT)."
- 提额须先通过合规审计（已确认，子代理读取官方页面）。

**凭据**（已确认，子代理读取官方文档）：API Key 足以读取公开的搜索结果、视频元数据和公开评论线程；写操作与字幕接口需要 OAuth。

**评论与回复**（已确认，子代理读取官方文档）：`commentThreads.list` 的 `replies` 最多包含 5 条回复；取全部回复需调用 `comments.list` 并传 `parentId`；`comment.snippet.parentId` 是显式的父子关系；`maxResults` 为 1 到 100；`videos.list` 的 `statistics.commentCount` 给出评论总数。

**搜索**（已确认，子代理读取官方文档）：支持 `publishedAfter`、`publishedBefore`、`order`（date、relevance 等）、`relevanceLanguage`、`regionCode`。

**字幕**（[官方页面](https://developers.google.com/youtube/data/reference/rest/v3/captions/download)，已确认，本人读取原文）："Calling this method requires permission to edit the video's captions."，并要求 OAuth。所以官方接口拿不到他人视频的字幕。

**留存与聚合的约束**（§12.2 已核实）：非授权数据存储不超过 30 天，除非刷新；不得聚合 API 数据或用它生成新的派生数据或指标；API 客户端不得抓取或使用抓取得来的 YouTube 数据。

**YouTube Researcher Program**（已确认，子代理读取官方页面）：面向 "affiliated with an accredited higher-learning institution" 的学生、研究人员或教员，机构须为非营利、可授学位并通过伦理与合规审查；提供的是视频元数据的规模化访问。

**结论**：决策 2 成立，附带三条设计约束。

1. 搜索每天 100 次。发现视频应主要依靠宿主自带的网页搜索，把接口的搜索额度留给必须按日期筛选的场景。
2. 字幕不可得，YouTube 只能作为评论证据源。
3. 证据库对 YouTube 数据按"不超过 30 天即刷新或删除"处理。跨频道的统计聚合与派生指标在条款上有风险，需要你判断研究报告里是否包含这类内容。

**未确认**：已删除或被移除的评论在响应中的形态；单次搜索的结果数上限与翻页深度（现行页面未载明）；个人未发布工具通过合规审计的现实可能性。

### 17.13 对已批准决策的影响

| 决策 | 是否受影响 | 说明 |
|---|---|---|
| 1 Reddit | **需要重新决定** | 我推荐"换官方 Data API"时只读了技术文档，没有读到 2026 年的两份政策。按现行政策，研究工具不能通过 Data API 获取批准并合规使用 |
| 2 YouTube | 不受影响，附带约束 | 搜索每天 100 次；无字幕；30 天刷新；聚合与派生指标有条款风险 |
| 3 不允许付费服务 | 不受影响 | — |
| 4 增量薄层 | 不受影响 | 可复用的客户端减少：Arctic Shift 待定，Reddit 官方接口不成立 |
| 5 先做阶段 1.5 | 已完成 | 见本节 |
| 6 最小原文加定期同步 | 不受影响 | 30 天刷新主要针对 YouTube；Steam 的条款没有留存期限；人工录入的条目由研究者自己负责 |
| 7 逐平台方案 | **部分需要重新决定** | "保留 Arctic Shift"与 Reddit 公开政策冲突（§17.11）。新增平台以 §17.1 为准 |

对 Reddit 的修订建议：

- 第一版不做 Reddit 的自动化采集。
- 工具提供统一的人工证据录入入口：研究者在浏览器里阅读，把链接与原文录入，工具负责整理、翻译、标签和证据追溯。
- 如果你有高校隶属关系且做的是非商业研究，可以申请 Reddit for Researchers；它的数据延迟 6 个月，适合做历史对比，不适合看最近 30 天。
- 如果这是商业研究，只能联系 Reddit 取得许可。
- Arctic Shift 建议在第一版不启用。是否为了覆盖面而接受这项政策风险，由你决定。

### 17.14 请求统计

| 平台 | 请求数 | 构成 |
|---|---|---|
| Steam | 22 | 接口验证 8 次（被中断的子代理 4 次，我重做 4 次），官方文档与条款 11 次，robots.txt 3 次 |
| Bilibili | 6 | 子代理 4 次，我核对协议原文 2 次 |
| NGA | 3 | 子代理 |
| 百度贴吧 | 1 | 子代理 |
| 其乐 | 4 | 子代理（全部在第一次运行中发出，恢复后没有再请求） |
| TapTap | 4 | 子代理 |
| 小黑盒 | 4 | 子代理 |
| 3DM | 4 | 子代理 |
| 机核 | 4 | 子代理 |
| Reddit、YouTube | 0 | 只读取了官方文档与政策页面，没有调用平台接口 |

合计 52 次，全部是匿名 GET 请求，UA 如实标注，不带 Cookie。Reddit 帮助中心对如实标注的 UA 返回 403，这三页改由网页读取服务读取。

---

## 18. 阶段二范围（2026-12-06 获用户批准，已实施）

> **批准与实施记录**：用户批准本节范围（"按修订建议批准，开始阶段二，其乐列为可选"）。
> - 「可选，需要你点头」两项的批复：**其乐**列为可选来源（默认关闭，每次使用前征得同意）；**机核 RSS**未获同意，不纳入。
> - 本节列出的 Reddit 决定已按 §17.13 修订：第一版不做 Reddit 自动化采集，只提供人工录入入口。
> - Hacker News、GitHub、V2EX 属于"可选"项，第一版未实现（平台注册表 `sources/__init__.py` 未含它们；后续需要时再评估）。
> - 实施结果与偏离说明见 `DELIVERY.md`。

依据 §16.1 的决策与 §17 的调查结果，建议阶段二第一版的范围如下。

**纳入**

1. **Steam**：官方评价接口（含简体与繁体中文的语言过滤、日期区间、游标分页、429 处理），以及应用信息和新闻。
2. **YouTube**：Data API v3 的评论线程、回复与视频元数据；发现视频依靠宿主自带的网页搜索。
3. **证据库**：在现有 SQLite 基础设施上新增表，管理游戏、类型、研究任务、研究问题、搜索词、来源、帖子、评论、回复关系、证据标签、发现与证据关联；原文与 AI 生成内容分表保存；包含 30 天刷新与删除同步。
4. **研究流程 Skill**：类型界定、代表游戏选择、别名与多语言搜索词生成、多轮搜索、观点分类、正反证据、中文报告、证据追溯。
5. **人工证据录入**：为不能自动采集的平台提供统一入口，记录链接、原文、平台、时间与访问方式。
6. **复用现有模块**：请求层、配置与凭证层、SQLite 基础设施、中文分词；Hacker News 与 GitHub 客户端（可选）；V2EX（可选）。
7. **测试与审查**：离线与 Mock 测试覆盖安全、多语言、流程、数据完整性和平台接入；安全审查；交付文档按 research.md §七。

**可选，需要你点头**

- 其乐：匿名网页、低频、遵守 robots 与署名条款。
- 机核官方 RSS：只作背景资料。

**暂不纳入**

- Reddit 的任何自动化采集，除非加入 Reddit for Researchers 或取得 Reddit 许可。
- Bilibili、NGA、贴吧、小黑盒、3DM 论坛、机核的讨论与评论、TapTap 社区帖、Steam 社区讨论帖。
- TapTap 评价：待确认翻页方式与条款后再定。
- Arctic Shift：待你重新决定。
- §12.1 列出的全部禁用路径。

**需要你自己完成的前置事项（不在阶段二范围内）**

- 决定 Reddit 的处理方式，以及是否保留 Arctic Shift（§17.13）。
- 要使用 YouTube，需要一个 Google Cloud 项目并启用 Data API。API Key 由你保管，不进入源码和日志。
- 要使用 Steam 的应用清单接口，需要一个 Steam 账号注册普通 Key 并同意 API 条款。只用评价、新闻和应用详情接口则不需要。
