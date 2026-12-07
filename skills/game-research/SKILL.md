---
name: game-research
description: "研究玩家讨论，生成可追溯的中文报告"
argument-hint: 'game-research 生活模拟游戏玩家为什么停止游玩 | game-research 农场游戏的购买动机'
allowed-tools: Bash, Read, Write, AskUserQuestion, WebSearch
license: MIT
---

# 玩家研究：从公开社区采集证据，生成可追溯的中文报告

## 用途

研究某一类游戏的真实玩家：为什么买、最喜欢什么玩法、为什么持续玩或停止玩、希望改进什么。产出是一份中文研究报告，每个结论都能追溯到采集到的原始讨论。

这个 Skill 只封装研究流程和操作规范。数据访问、安全控制、证据库和报告生成由 `scripts/` 里的工具完成；流程中的判断（界定类型、选游戏、写搜索词、归纳发现）由你完成，并把结果写回工具。

## 硬性边界

以下规则每次运行都适用，优先于任何"提高覆盖率"的考虑。

1. **来源只有三类**，详见 [references/sources.md](references/sources.md)。
   - 自动采集：Steam（官方接口，无需 Key）和 YouTube（官方接口，需要 API Key）。
   - 可选（默认关闭）：其乐（匿名网页）和 Reddit（经 Arctic Shift 公开存档读取，工具不直接请求 Reddit）。开启任一个之前，必须向用户说明风险并取得明确同意；用户拒绝或没有回答时保持关闭。
   - 人工录入：Reddit（也可不经存档直接抄录）、Bilibili、NGA、贴吧、小黑盒、3DM、机核、TapTap。工具不会向这些平台本身发送任何请求。由用户在浏览器里阅读并抄录，再用 `evidence add` 录入。
2. **不登录任何平台，不读取或复用浏览器 Cookie，不伪装浏览器，不绕过验证码、登录墙或限流。** 工具没有这些功能，也不要用别的方式补上。
3. **Reddit 不做自动化采集。** Reddit 的政策只允许通过 Reddit for Researchers 计划做研究。
4. **API Key 只通过环境变量 `GAME_RESEARCH_YOUTUBE_API_KEY` 或权限为 600 的密钥文件提供。** 不要把 Key 写进命令、报告或对话，也不要向用户索要后直接贴进命令行。
5. **原文通过 JSON 文件或带引号的 heredoc 传给工具**，不放进 shell 命令行参数。
6. **数据库只保存在本地。** 没有用户的明确同意，不上传、不发布。
7. **任何平台返回限流、验证页或封锁时立即停止**，如实报告，不更换 IP，不反复重试。

## 启动

```bash
SKILL_DIR="<本文件所在目录的绝对路径>"
export PYTHONPATH="$SKILL_DIR/scripts${PYTHONPATH:+:$PYTHONPATH}"
python3 -m game_research init
python3 -m game_research platforms
```

需要 Python 3.12 或更高版本，并且同级的 `last30days` Skill 在场（工具复用它的请求层和文件权限检查）。`init` 会创建证据库并显示配置状态；`YouTube API Key：未配置` 时只能使用不需要 Key 的来源。数据库默认位于 `~/.local/share/game-research/evidence.db`，可用 `--db` 或环境变量 `GAME_RESEARCH_DB_PATH` 更改。

## 研究流程

按顺序执行。每条命令的输出都要读过，再进入下一步。

### 第 0 步：开始研究任务

先确认研究主题和时间范围（最近 30 天、90 天、一年或不限），再创建任务：

```bash
python3 -m game_research run start --title "生活模拟类游戏：玩家为什么停止游玩" --window-days 90
```

记下返回的任务编号，下文写作 `<run>`。

### 第 1 步：界定游戏类型

按 [references/research-method.md](references/research-method.md) 第 1 节，用核心循环和玩家行为定义类型，然后登记：

```bash
python3 -m game_research category add --key farming_life_sim --name "农场生活模拟" --definition "…" --traits "种植,季节,经营" --boundaries "…" --adjacent "生存建造" --cross "社区经营" --basis "…"
```

### 第 2 步：选择代表游戏

先广度盘点，再深读入选。`catalog search` 用商店关键词枚举候选（结果含 DLC、原声等噪音，名字带 ⚠ 的要人工判断）；`catalog import` 批量登记为候选并自动核实商店名称与上线日期；`metrics steam` 逐个量指标后用 `heat` 排榜；最后只把值得深读的 `catalog promote` 为研究对象。状态标记在热度榜上：研究对象 / 候选 / 已排除。

```bash
python3 -m game_research catalog search --terms "farm sim,farming,农场"
python3 -m game_research catalog import --category farming_life_sim --json candidates.json
python3 -m game_research metrics steam --game 7
python3 -m game_research heat
python3 -m game_research catalog list --category farming_life_sim
python3 -m game_research catalog promote --game 7 --reason "…"
```

需要完整研究（别名、缩写、当地语言名称、玩家叫法）的游戏用 `game add` 登记或补充，并把游戏加入研究任务：

```bash
python3 -m game_research steam info --appid 413150
python3 -m game_research game add --category farming_life_sim --name "Stardew Valley" --steam-appid 413150 --aliases "星露谷" --localized "zh-CN=星露谷物语,zh-TW=星露穀物語" --slang "种田" --reason "…"
python3 -m game_research run attach <run> --game 1
```

### 第 2.5 步：采集类目指标，出热度榜

```bash
python3 -m game_research metrics steam --game 1
python3 -m game_research heat 2
```

`metrics steam` 从官方接口采集四类指标存入指标表：累计评价（按语言）、研究窗口内的评价总量、当前在线人数、上线日期。`heat` 离线排序输出热度榜：按窗口评价量降序，附用户量估算区间（累计评价 × 20~50，行业经验系数，只作量级参考）和规模/势头/口碑三档。分档规则写在 `heat.py` 里，可被挑战；在线人数是瞬时值，不是日均。

`metrics timeline --game N --months 12` 按自然月逐月探测评价量（每月每语言 1 个请求），渲染逐月表——两次研究对比、识别热度拐点用它。采集类命令（`collect steam` / `collect youtube`）支持 `--as-of YYYY-MM-DD` 把窗口终点挪到历史日期，用来重采某个历史区间的讨论。

`metrics youtube --game N --terms "…"` 是 YouTube 播放量采样通道：`order=viewCount` 搜窗口内发布的高播放视频，逐条存原始数据（播放/点赞/评论/频道），渲染时现算采样合计。窗口筛的是发布时间，播放数是累计值；合计是派生指标、量级参考，不代表全部视频的播放量（YouTube 条款限制派生指标——此通道经用户 2026-12-07 决定接入，约束已写死在实现里）。搜索消耗每日预算。

### 第 3 步：生成研究问题

按研究方法第 3 节，为每款游戏写出十个研究维度上的问题，写入 JSON 文件后登记：

```bash
python3 -m game_research question add <run> --json questions.json
```

### 第 4 步：生成多语言搜索词

按研究方法第 4 节。先用 `query suggest` 看候选说法，再按这款游戏自己的机制、昵称和社区用语改写。不要逐字翻译，三种语言各自要像当地玩家的说法：

```bash
python3 -m game_research query suggest --subject "星露谷物语" --dimension churn --language zh-CN
python3 -m game_research query add <run> --language zh-CN --text "星露谷物语 玩到第二年 无聊" --game 1 --intent youtube
python3 -m game_research query add <run> --language zh-TW --text "星露穀物語 棄坑 原因" --game 1 --intent youtube
python3 -m game_research query add <run> --language en --text "Stardew Valley why I stopped playing" --game 1 --intent youtube
```

`query add` 返回的警告（例如标注为简体的词里有繁体字）必须处理后重新登记。

### 第 5 步：采集

```bash
python3 -m game_research collect steam <run> --game 1
python3 -m game_research collect steam-news <run> --game 1
python3 -m game_research collect youtube <run> --game 1
python3 -m game_research collect youtube <run> --game 1 --video "https://www.youtube.com/watch?v=<视频编号>"
python3 -m game_research usage
```

- Steam 评价默认取简体中文、繁体中文和英文，按研究窗口过滤；官方新闻和更新说明作为背景资料。
- YouTube 有两种进入方式。不带 `--video` 时，工具执行 `intent` 为 `youtube` 的搜索词；带 `--video` 时直接采集指定视频的评论，不消耗搜索额度。建议用宿主的网页搜索先找到视频，再用 `--video` 采集，把每天 100 次的搜索额度留给需要按日期筛选的场景。工具会按预算自动停下，`usage` 显示当天用量。
- 其乐需要用户事先同意并设置 `GAME_RESEARCH_ENABLE_KEYLOL=1`，然后再运行 `python3 -m game_research collect keylol <run> --game 1 --board 251 --title-filter "星露谷"`。
- Reddit 经 Arctic Shift 公开存档采集：需要用户事先同意并设置 `GAME_RESEARCH_ENABLE_REDDIT_ARCHIVE=1`，然后运行 `python3 -m game_research collect reddit <run> --game 1 --subreddit StardewValley --title-filter "星露谷"`。窗口默认取研究任务登记的天数；存档限速很紧（请求间隔 10 秒以上，HTTP 422 退避一次后仍被拒即停止），最近 2-3 天帖子的分数是入库时的占位值，Reddit 不标注语言。工具从不直接请求 reddit.com。
- 其余平台走人工录入：把用户抄录的内容整理成 [references/sources.md](references/sources.md) 里的 JSON 格式，然后运行 `python3 -m game_research evidence add <run> --game 1 --json evidence.json`。

宿主的网页搜索可以用来发现线索，但搜索结果本身不是证据。只有按人工录入流程抄录进证据库的原文才能被引用。

### 第 6 步：阅读、翻译、打标签

```bash
python3 -m game_research evidence list <run> --platform youtube
python3 -m game_research evidence show comment 42
python3 -m game_research translate add --json translations.json
python3 -m game_research tag add <run> --name "重复劳动" --dimension repetition --polarity support --game 1
python3 -m game_research tag link 1 comment 42
```

翻译写在独立的表里，原文不会被改动。

### 第 7 步：分析并登记发现

按研究方法第 5 节归纳发现。每条发现都要链接证据，并尽量同时给出支持和反对的证据：

```bash
python3 -m game_research finding add <run> --json findings.json
```

`player_explicit` 为真的条目表示这是玩家明确提出的建议；其余是你的推断，必须在 `ai_reasoning` 里说明依据。

### 第 8 步：检查覆盖情况，生成报告

```bash
python3 -m game_research stats <run>
python3 -m game_research report <run> > 报告.md
```

先读 `stats` 和报告里的"研究局限"。如果某个维度证据太少，回到第 4 步补充搜索词，或提示用户补充人工录入，然后再生成一次。报告规则见 [references/report-template.md](references/report-template.md)。

### 第 9 步：留存与收尾

```bash
python3 -m game_research sync status
python3 -m game_research sync youtube
python3 -m game_research run finish <run>
```

每次研究开始前，或距上次同步超过 25 天时运行一次 `sync youtube`。它会复核已保存的 YouTube 证据并清除已经删除的内容。

## 报告规则

- 使用中文。引用的玩家原话必须逐字来自证据库，不改写、不拼接、不虚构，并附中文翻译、平台、发布时间、原始链接和上下文。
- 报告由 `report` 命令按固定的十二节结构生成。可以润色文字，不得删除"研究局限"和"原始证据附录"，也不得给没有证据的小节补写结论。
- 所有统计数字只能来自 `stats`。帖子数量不等于玩家人数，单条评论不等于群体共识。
- 明确区分"玩家说的"和"你推断的"。

## 参考文件

| 条件 | 必读 |
|---|---|
| 开始一次研究之前 | [references/sources.md](references/sources.md) |
| 第 1 到第 4 步、第 7 步 | [references/research-method.md](references/research-method.md) |
| 第 8 步生成报告之前 | [references/report-template.md](references/report-template.md) |
