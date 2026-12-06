# 交接文档：游戏玩家研究工具（last30days fork 改造）

> **写给**：接手本项目的下一个会话。假设你对之前的对话一无所知。请先完整读完本文，再读 `research.md` 和 `PHASE1_AUDIT.md`。
> **写于**：2026-12-06。**状态**：阶段二第一版的代码、测试和 Skill 文档已写完，但阶段二**尚未完成**，见第 8 节。

> **⚠️ 2026-12-07 更新：本文第 8 节的 P0 与 P1 已全部处理，现状以 `DELIVERY.md` 为准。**
> 要点：fake-IP 问题已定稿——工具在运行时自动检测，不做任何配置、不写死网段：非公开地址只有出示系统信任的、签给所请求域名的证书才连接，本机与链路本地地址一律不接触（方向由用户确定，机制是本会话选的 TLS 身份核验；中途一度被写死成放行 198.18.0.0/15，已被用户否决并删除，经过见 DELIVERY.md §5.6）；真实联网端到端已验证（Steam 评价、新闻、完整研究流程与中文报告，示例库在默认位置 `~/.local/share/game-research/evidence.db`）；交付文档在 `DELIVERY.md`；`PHASE1_AUDIT.md` 的状态行与 §18 已更新。仍待用户决定的事项见 DELIVERY.md §8.4（提交/PR、CI 覆盖率、README、YouTube Key、其乐在线验证同意、其乐客户端隐式使用系统代理）。本文其余内容保留作历史记录。

---

## 1. 一句话现状

阶段一（原项目审计）和阶段 1.5（缺失平台的接入调查）已完成并获用户批准。阶段二第一版的代码、82 个测试和 Skill 文档已经写好并通过（仓库完整套件里的 50 个失败已对照确认是原有问题）。但阶段二**还有四件事没做完**：**工具的真实网络路径在这台机器上跑不通**（原因已查明，需要用户决定怎么处理）、**实际使用示例只做了一半**、**交付文档没写**、**什么都没提交**。

---

## 2. 背景与必读文件

| 文件 | 作用 | 注意 |
|---|---|---|
| `research.md` | 用户给的任务书：两阶段流程、安全规则、改造目标、交付要求 | 用户的文件，不要改 |
| `PHASE1_AUDIT.md` | 阶段一审计报告 + 阶段 1.5 平台调查 + 已批准的决策 + 阶段二范围建议 | §16.1 是决策记录，§17 是平台结论，§18 是范围建议 |
| `HANDOFF.md` | 本文 | 读完即可开始工作 |
| `AGENTS.md` | 仓库原有的工程规则（变更日志、版本锁步、覆盖率门槛等） | 仍然适用 |

- 项目目录：`/Users/eason/workspace/games/life-simulation-game-research`
- 这是 `mvanhorn/last30days-skill` v4.9.0 的 fork（远端 `easonchan17/last30days-skill`），HEAD 为 `f9dadcaf`，分支 `main`。
- 用户的最终目标：把一个"近 30 天热点研究"的 Agent Skill 改造成**多语言游戏玩家研究工具**——研究者用中文输入主题，工具从公开社区采集玩家讨论，保存可追溯的原始证据，生成中文研究报告。

---

## 3. 用户已批准的决策（不要重新讨论）

这些是用户明确批准的，记录在 `PHASE1_AUDIT.md` 的 §16.1 和 §17.13。

| # | 事项 | 生效方案 |
|---|---|---|
| 1 | Reddit | **只做人工录入**，不做任何自动化采集。Reddit 的政策规定研究用途只能走 Reddit for Researchers 计划 |
| 2 | YouTube | 只用官方 Data API v3（评论、回复、视频信息）；不用 yt-dlp、ScrapeCreators、SSH 路由；不取字幕 |
| 3 | 付费服务 | 一律不允许，包括托管模型重排序 |
| 4 | 架构 | 增量薄层：新增独立的 Skill 和证据库，以库方式引用引擎模块；**原 Skill 的核心文件不改** |
| 5 | Arctic Shift | 从保留清单里去掉（与 Reddit 公开政策冲突） |
| 6 | 其乐 | 可选来源，默认关闭，每次使用前都要征得用户明确同意 |
| 7 | 证据留存 | 最小原文加定期同步（不超过 30 天），删除已消失的内容 |
| 8 | 机核 RSS | 用户没有点头，**不纳入** |

各平台的最终结论见 `PHASE1_AUDIT.md` §17.1。能自动采集的只有 Steam 评价、YouTube 评论，以及附带条件的其乐帖子。

---

## 4. 必须遵守的边界

**安全边界（用户的硬性规则）**

- 不登录任何平台，不读取或复用浏览器 Cookie，不伪装浏览器，不绕过验证码、登录墙或限流，不换 IP。
- Bilibili、NGA、贴吧、小黑盒、3DM、机核、TapTap、Reddit **只允许人工录入**，工具不向它们发送任何请求。不要"顺手"加自动采集。
- 其乐默认关闭。要用它，先向用户说明风险并取得明确同意。
- API Key 只通过环境变量或权限 600 的文件提供；不写进命令、报告、对话、日志或数据库。
- 任何平台返回限流、验证页或封锁时立即停止并如实报告。

**工程边界**

- **不要提交或推送**，除非用户明确要求。当前分支是 `main`。
- 不要修改 `skills/last30days/` 下的任何已有文件（决策 4）。新代码只调用它的模块。
- `AGENTS.md` 的规则仍然有效：功能 PR 要加 `changelog.d/<PR号>.added.md`，绝不直接改 `CHANGELOG.md`、绝不改版本号；覆盖率门槛 `fail_under` 不能降；如果改 `README.md`，要同步 12 种语言的译文。
- 仓库里有一个测试会扫描所有 `skills/*/SKILL.md`，要求 frontmatter 的 `description` 不超过 60 个字符（`tests/test_doctor_cache.py`）。

---

## 5. 仓库里现在有什么

`git status` 只有未跟踪项，**没有任何已跟踪文件被修改**：

```
?? PHASE1_AUDIT.md
?? HANDOFF.md
?? research.md
?? skills/game-research/
?? tests/game_research/
```

### 新增的 Skill：`skills/game-research/`

| 文件 | 用途 |
|---|---|
| `SKILL.md` | Skill 主文件：硬性边界、九步研究流程、每一步对应的命令、参考文件路由 |
| `references/sources.md` | 平台清单、禁用的访问方式、凭证配置、人工录入的 JSON 格式、留存规则 |
| `references/research-method.md` | 类型界定、选代表游戏、研究问题、多语言搜索词方法、十个维度的分析要点、偏差控制 |
| `references/report-template.md` | 报告的十二节结构与写作规则 |
| `scripts/game_research/cli.py` | 命令行（嵌套子命令，如 `collect steam`） |
| `scripts/game_research/config.py` | 设置与凭证解析、诚实的 User-Agent、密钥脱敏 |
| `scripts/game_research/transport.py` | JSON 接口的传输层：只允许 https 和白名单主机，禁止 Cookie 与 Authorization 头，429 映射 |
| `scripts/game_research/engine.py` | 桥接 last30days 引擎模块（`lib.http`、`lib.env`、`lib.private_files`） |
| `scripts/game_research/db.py` | SQLite 表结构与迁移 |
| `scripts/game_research/repository.py` | 增删改查；原文与 AI 输出分表；回复关系解析；统计 |
| `scripts/game_research/sources/__init__.py` | **平台注册表**：决定每个平台能以什么方式采集（auto / opt-in / manual） |
| `scripts/game_research/sources/steam.py` | Steam 官方评价、新闻、应用信息 |
| `scripts/game_research/sources/youtube.py` | YouTube Data API v3：搜索、视频信息、评论线程、回复 |
| `scripts/game_research/sources/keylol.py` | 其乐匿名网页读取：robots 检查、限速、请求上限、遇到验证即停、Discuz 页面解析 |
| `scripts/game_research/collect.py` | 三条采集流程，把原文写进证据库并记录来源、完整度和限制 |
| `scripts/game_research/evidence.py` | 人工录入（整批先校验再写入）和 JSON 导入器 |
| `scripts/game_research/queries.py` | 十个研究维度、三种语言、搜索词检查、平台语言码统一 |
| `scripts/game_research/lexicon.py` | 每个维度、每种语言分别写的候选说法 |
| `scripts/game_research/retention.py` | 复核 YouTube 与其乐证据，清除已删除内容 |
| `scripts/game_research/report.py` | 生成中文报告（固定十二节） |
| `scripts/game_research/textutil.py` | 其乐页面的 HTML 转文本 |

### 新增的测试：`tests/game_research/`

`test_contract.py`（注册表即决策记录；Skill 文档与命令一致）、`test_security.py`（传输层策略、密钥不落库、作者标识哈希）、`test_sources.py`（三个客户端对着仿真响应）、`test_flow.py`（离线端到端流程和命令行）、`test_multilingual.py`、`test_retention.py`，以及 `conftest.py` 和 `support.py`（全部是编造的数据，没有真实用户内容）。

---

## 6. 工具怎么工作（给维护者的地图）

**命令一览**（都需要 `PYTHONPATH=skills/game-research/scripts`，形式为 `python -m game_research <命令>`）

| 命令 | 作用 |
|---|---|
| `init`、`platforms`、`usage` | 创建证据库、列出平台与研究维度、显示当天 API 用量 |
| `category add`、`game add` | 登记游戏类型和代表游戏 |
| `run start`、`run attach`、`run finish` | 研究任务的开始、加入游戏、结束 |
| `question add`、`query add`、`query suggest` | 研究问题、多语言搜索词、候选说法 |
| `collect steam`、`collect steam-news`、`steam info` | Steam 评价、官方新闻、查询 AppID |
| `collect youtube`（可用 `--video` 直接指定视频） | YouTube 评论与回复 |
| `collect keylol` | 其乐帖子（需开启） |
| `evidence add`、`evidence list`、`evidence show` | 人工录入与查看证据 |
| `translate add`、`tag add`、`tag link` | 翻译、证据标签 |
| `finding add`、`stats`、`report` | 登记 findings、覆盖率统计、生成报告 |
| `sync youtube`、`sync keylol`、`sync status` | 留存复核 |

**关键设计点**

- 命令行用**嵌套子命令**实现两词命令。argparse 按空格切分参数，`"collect steam"` 不能作为单个选项名。
- 证据库里原文（`threads`、`comments`、`reply_relations`）和 AI 输出（`translations`、`findings`）在不同的表里，AI 输出只能按编号引用原文。
- 作者标识不落库。统计独立作者数用的是带本地随机密钥的哈希值 `author_key`。Steam 评价的原始链接是 Valve 的固定格式，本身含作者的公开档案编号，这一点已在文档中说明。
- YouTube 的 `search.list` 每天 100 次额度，工具按 `GAME_RESEARCH_YOUTUBE_SEARCH_BUDGET`（默认 80）计数并在用完后停止搜索。用 `--video` 直接指定视频不消耗搜索额度。
- Steam 请求用文档写法 `input_json`，语言用 `schinese`、`tchinese` 等代码；入库时统一成 `zh-CN`、`zh-TW`、`en`。
- 其乐客户端：诚实的 UA、不登录、不带 Cookie、每个请求间隔 5 秒、每次运行最多 12 个请求、先读 robots.txt、遇到非 200 状态或验证页立即停止。

---

## 7. 如何运行与测试

```bash
cd /Users/eason/workspace/games/life-simulation-game-research
export PYTHONPATH=skills/game-research/scripts

# 新工具的测试（82 个，约 1 秒）
.venv/bin/python -m pytest tests/game_research -p no:cacheprovider

# 新工具的覆盖率（当前 92%）
PYTHONPATH=skills/game-research/scripts .venv/bin/python -m pytest tests/game_research -q -p no:cacheprovider --cov=game_research --cov-report=term
rm -f .coverage

# 仓库完整套件（约 2 分钟）。注意不要再加 -q：项目配置里已经有一个，再加会把汇总行压掉
.venv/bin/python -m pytest tests -p no:cacheprovider -n 4 --dist worksteal
```

用本项目的 `.venv/bin/python`（3.14.10）。`uv run` 在这台机器上会打印一条 `VIRTUAL_ENV` 不匹配的警告，无害。

---

## 8. 测试结果与未完成事项

### 8.1 测试结果（2026-12-06 实测）

- **新工具**：82 个测试全部通过；覆盖率 92%（传输层 99%）。
- **仓库完整套件**（含新工作）：13809 通过、50 失败、33 跳过、340 个子测试通过，用时约 102 秒，pytest 退出码 1。
- **这 50 个失败与本次改动无关，已做对照确认**：
  - 它们全部落在原有引擎的 6 个测试文件里：`test_bird_x.py`（4）、`test_pr07_media_social_fetcher_security.py`（1）、`test_pr08_x_bird_search_security.py`（26）、`test_pr16_job_boards_ssrf_redos.py`（1）、`test_pr19_bird_search_xquik.py`（17）、`test_pr35_x_backends_bird_search_reliability.py`（1）。
  - 在一个**不含任何新工作的干净检出**上只跑这 6 个文件：50 失败、440 通过、1 跳过，失败的测试与完整套件里的**逐条相同**。
  - 日志里的报错指向本机 Node 版本过旧（v20.4.0）：`SyntaxError: Unexpected token 'with'`（测试脚本用了 JSON 导入属性语法）和 `'node:module' does not provide an export named 'register'`。
  - **没有做的事**：没有逐条核对全部 50 个失败的报错，也没有在升级 Node 之后复验。日志在 `/tmp/gr-dev.aKhWGd/full-suite.log` 和 `baseline.log`，可能已被清理。
- 重跑对照的方法（注意不能用 `git archive`，见第 10 节）：

```bash
B=$(mktemp -d); git checkout-index -a --prefix="$B/"
( cd "$B" && /Users/eason/workspace/games/life-simulation-game-research/.venv/bin/python -m pytest \
    tests/test_bird_x.py tests/test_pr07_media_social_fetcher_security.py tests/test_pr08_x_bird_search_security.py \
    tests/test_pr16_job_boards_ssrf_redos.py tests/test_pr19_bird_search_xquik.py tests/test_pr35_x_backends_bird_search_reliability.py \
    -p no:cacheprovider )
rm -rf "$B"
```

### 8.2 一条被纠正过的误判

写本文初稿时我曾写"有一条新测试在完整并行套件里失败，是测试之间的干扰"。**这是错的。** 回看时间线，那次完整运行是在我修正测试替身之前启动的，失败的是一个确定性的测试缺陷（替身返回的数据层级不对），单独跑和完整跑都失败。修正之后的完整运行里它是通过的。写在这里是为了提醒：看到"单独通过、合在一起失败"时，先核对两次运行用的是不是同一份代码，再怀疑干扰。

### 8.3 未完成事项（按优先级）

**P0：真实网络路径在这台机器上跑不通，需要用户决定**

- 现象：`python -m game_research steam info --appid 413150` 报 `请求失败（HTTP None）：URL Error: refused non-public address`。
- 根因（已确认）：这台机器上所有外部域名都解析到 `198.18.x.x`（例如 `api.steampowered.com → 198.18.0.46`）。这是代理工具 fake-IP 模式的地址段。新工具复用的引擎传输层带有防 SSRF 检查（`skills/last30days/scripts/lib/public_host.py` 的 `resolve_public_addresses`），要求解析出的每个地址都是公开地址，否则拒绝连接，且**没有开关**。
- 同样的请求用 `curl` 可以成功，所以接口本身和请求格式没有问题。
- 下一步：先在普通终端里运行 `python3 -c "import socket; print(socket.getaddrinfo('api.steampowered.com', 443))"`。如果还是 `198.18.x.x`，说明是用户本机的代理或 VPN 工具（Clash、Surge 一类的 TUN 模式）造成的，而不只是我这个会话的沙箱环境。
- 这是一个需要用户决定的问题，两个方向：让用户把代理工具对这些域名改成真实解析；或者给工具加一个有文档说明的备用传输层（不走引擎的公开地址检查，但仍保留 https、主机白名单、无 Cookie 等限制）。**不要擅自关闭或绕过引擎的安全检查。**
- 因此，**工具自身的真实联网端到端运行在本会话中没有验证成功**。

**P1：完成实际使用示例**（`research.md` §七.7 要求）

只做到第一步：登记了一个游戏类型 `farming_life_sim`。之后 `steam info` 因上面的网络问题失败，流程中断。当时用的临时数据库已随临时目录删除，从头重做即可。

**P1：写交付文档**（`research.md` §七要求的 8 项：改造总结、文件修改清单、平台支持清单、费用清单、安全审查、测试结果、实际使用示例、未完成事项）。素材都在 `PHASE1_AUDIT.md` 和本文里，但文档本身没写。

**P1：更新 `PHASE1_AUDIT.md`**：§18 仍写着"阶段二范围建议（待用户确认）"，用户已经确认（"按修订建议批准，开始阶段二，其乐列为可选"），头部状态行也还停留在"阶段二尚未开始"。

**P2：需要用户点头的工程决定**

- `pyproject.toml` 的覆盖率 `source` 只包含 `skills/last30days/scripts`，新包没有纳入 CI 的覆盖率统计（单独测量是 92%）。要不要加进去由用户决定，加了会改变总覆盖率数字。
- 变更日志片段没写，因为没有 PR 编号。开 PR 时需要加 `changelog.d/<PR号>.added.md`。
- 是否提交、是否开 PR、是否更新 README（含 12 种语言译文），都等用户发话。

**尚未验证的清单**

- 工具通过自己的传输层访问 Steam 接口（请求格式曾用 `curl` 实测：`input_json` 传语言列表和日期区间有效，返回了区间内的简体中文评价）。
- YouTube 路径从未真实运行过，因为没有 API Key。所有 YouTube 行为都只对着仿真响应测试过。
- 其乐解析器依据的是 2026-12-06 用 `curl` 看到的一个版块页和一个帖子页的结构，没有通过工具在线验证过；而且在线验证需要用户同意。
- Steam 匿名调用的具体速率上限未知；YouTube 单次搜索的结果数上限和翻页深度未知。

---

## 9. 建议的下一步顺序

1. 读 `PHASE1_AUDIT.md` 的 §16.1、§17.1、§17.13、§18。
2. 跑一遍新工具的测试（第 7 节），确认 82 个仍然通过。
3. 向用户说明 fake-IP 问题，请其在两个方向里做选择，再实现。
4. 网络通了之后做一次小规模的真实运行：`steam info`，然后对一个真实 AppID 运行 `collect steam`（一两页即可），再走完 `evidence list` → `finding add` → `stats` → `report`，作为实际使用示例。
5. 写交付文档，更新 `PHASE1_AUDIT.md` 的 §18 和状态行。
6. 向用户汇报，并等待关于提交、PR、覆盖率统计的决定。

---

## 10. 这个会话里踩过的坑

- **带空格的子命令不能作为 argparse 的单个选项名**。之前的冒烟测试只跑过单词命令（`init`、`usage`），所以没发现；是端到端的命令行测试抓出来的。新增命令时注意 `cli.py` 里的 `action()` 闭包。
- **pytest 的 `-q` 加两次会压掉最终汇总行**。要拿到通过数和失败数，不要再加 `-q`。
- **管道后面的 `tail` 会掩盖前面命令的退出码**。有一次完整套件因为参数不合法根本没跑，退出码却显示 0。把输出写到文件，再单独把 `$?` 追加进去。
- **`pytest-timeout` 没有安装**，`--timeout` 参数会直接报用法错误。
- **zsh 不会对 `$VAR` 做分词**。把命令存进变量再执行会报"no such file or directory"，用 shell 函数代替。
- **不要凭估计写自动化补丁脚本里的断言数量**。这个会话里因此有两次脚本中途退出，文件停在半改状态。
- **验证"与我无关"要有对照**：在一个不含新工作的干净检出上跑同样的测试，而不是只凭失败内容判断。
- **做干净检出不要用 `git archive`**：仓库的 `.gitattributes` 把 `tests/`、`docs/`、`fixtures/` 设成了导出时忽略，`git archive` 导出的副本里没有测试目录，pytest 会报"file or directory not found"。用 `git checkout-index -a --prefix=<目录>/`（见 8.1）。
- **看到"单独通过、合起来失败"先核对是不是同一份代码**，见 8.2。
- 并行启动多个子代理会触发模型接口的账户速率限制（429），这个会话里 6 个里有 2 个中途失败。
- 这个环境里域名被解析到 fake-IP，见 8.3。
- `/tmp/gr-dev.aKhWGd/` 是本会话的临时目录，现在只剩两份测试日志（`full-suite.log`、`baseline.log`），可以整个删除。

---

## 11. 需要用户回答的问题

1. fake-IP 导致引擎传输层拒绝连接，选哪个方向处理（见 8.3 的 P0）？
2. 是否把新包加入 CI 的覆盖率统计？
3. 是否提交、开 PR、更新 README？
4. YouTube 的 API Key 什么时候提供？（没有它只能用不需要 Key 的来源）
5. 是否同意做一次其乐的在线验证？
