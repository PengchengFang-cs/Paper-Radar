# Paper Radar

每周自动扫描 arXiv、按你的研究方向两阶段打分、由 Claude 精读高分论文并总结领域风向，最后把周报推送到飞书（消息摘要 + 云文档归档）的无人值守 pipeline。

部署在 HPC 登录节点上（本项目跑在 Southampton Iridis 集群），由 systemd user timer 驱动，每周二凌晨自动运行。核心思路：**用大量论文测风向，用精准小池做精读**。

## 每周流程

```
周二 02:00（loginX001）
  ├─ 抓取     arXiv 5 个分类近 7 天全部论文（~1900 篇）
  ├─ 检索     BM25 + 语义向量(sentence-transformers) + RRF 融合 → top 1200
  ├─ 承接     合并上周高分论文（分数复用不重打；每篇最多承接一次即毕业）
  ├─ Stage 1  Claude Sonnet (--effort high)：相关性打分(1-5) → 质量打分(1-5)
  │           → 生成分层报告：新增完整条目 + 承接一行清单 + Quick Skim
  ├─ Stage 2  Claude Opus (--effort xhigh)：
  │           ① 风向：五个研究方向各写一段本周趋势（引用具体论文）
  │           ② 精读：新增 combined≥9 全池（上限 30），并行子 agent 抓 arXiv
  │              全文逐篇点评（方法核心/热点定位/可借鉴启发）→ 汇总 5-10 条 ideas
  ├─ 归档     报告导入为飞书云文档，存入指定文件夹
  └─ 推送     飞书消息：统计 + 风向 + 精读每篇一句话 + ideas + 云文档链接

周二 05:00（loginX002 看门狗）
  └─ 报告已存在→静默退出；主节点心跳仍在→仅提示；否则→通知并原地补跑
```

## 目录结构

```
run_radar.sh            入口脚本（含 --smoke 自检模式；守卫/心跳/超时/推送都在这里）
run_radar_fallback.sh   备用节点看门狗
routine_prompt.md       Stage 1 的 headless agent prompt
deep_review_prompt.md   Stage 2 的 headless agent prompt（风向 + 精读 + ideas）
config.yaml             研究方向、关键词、阈值、max_papers —— 打分的事实来源
fetch_papers.py         arXiv 抓取
retrieve.py             混合检索（BM25 + SBERT/TF-IDF + RRF）
carryover.py            承接池管理（存摘要、复用分数、一次承接即毕业）
feishu_docs.py          报告 → 飞书云文档（markdown 导入 docx）
skill/SKILL.md          pipeline 详细执行规范 → 安装到 ~/.claude/skills/paper-radar/
systemd/                四个 unit 文件 → 安装到 ~/.config/systemd/user/
.claude/settings.json   headless agent 的权限 deny 规则（禁读密钥文件）
docs/OPERATIONS.md      完整操作手册（含故障排查，比本文档更细）
memory/                 部署过程中踩坑与设计决策的记录（一条一文件）
CLAUDE.md               Claude Code 会话的工作区说明（关键事实速查表）
```

`output/`、`logs/`、`reports/` 是运行时产物，不入库。

## 部署步骤

### 1. 前置依赖

```bash
# Python 环境（conda，示例名 radar）
conda create -n radar python=3.11
<radar>/bin/pip install arxiv rank_bm25 scikit-learn pyyaml
<radar>/bin/pip install --index-url https://download.pytorch.org/whl/cpu torch
<radar>/bin/pip install sentence-transformers   # 语义检索，缺省回退 TF-IDF

# Claude Code CLI + Claude 订阅登录（交互式跑一次 claude 完成 OAuth）
npm install -g @anthropic-ai/claude-code
```

修改 `run_radar.sh` / 各 `.py` 顶部的 `RADAR_DIR`、`RADAR_PY` 为你的实际路径；把 `config.yaml` 的 `research_profile` 和 `keywords` 换成你的研究方向（这是打分的事实来源）。

### 2. 飞书（可选，不配则只出本地报告）

- **消息推送**：建群机器人 webhook，写入 `~/.claude/feishu.json`：
  `{"mode":"push","webhook_url":"https://open.feishu.cn/open-apis/bot/v2/hook/..."}`（chmod 600）
- **云文档归档**：飞书开放平台建企业自建应用（权限 `docx:document` + `drive:drive`，开机器人能力），云空间建目标文件夹并把应用加为可编辑协作者，然后写
  `/scratch/<user>/.secrets/feishu_app.json`（目录 700、文件 600）：
  `{"app_id":"cli_...","app_secret":"...","folder_token":"<文件夹URL末段>"}`
- **密钥永远不放进仓库和 $HOME 之外的可读位置**；`.claude/settings.json` 里的 deny 规则禁止 headless agent 读取这些文件，按你的路径改。

### 3. Skill 与定时任务

```bash
mkdir -p ~/.claude/skills/paper-radar && cp skill/SKILL.md ~/.claude/skills/paper-radar/
cp systemd/*.service systemd/*.timer ~/.config/systemd/user/
# 按你的节点名改两组 unit 里的 ConditionHost=（主节点 / 看门狗节点）
systemctl --user daemon-reload
systemctl --user enable --now paper-radar.timer          # 主节点
systemctl --user enable --now paper-radar-fallback.timer # 看门狗节点
loginctl enable-linger $USER                             # 两个节点都要，登出后 timer 才存活
```

> 为什么用 systemd user timer：很多集群禁用 crontab/at/scrontab，计算节点无外网，登录节点 + user timer + linger 往往是唯一可行路径。单节点部署也可以：只装主 timer，不装 fallback。

### 4. 验证

```bash
./run_radar.sh --smoke     # 零成本自检：依赖 / 两个模型通路 / 飞书配置
./run_radar.sh             # 手动跑一次完整 pipeline（消耗打分额度）
```

## 配置旋钮（config.yaml）

| 字段 | 作用 |
|---|---|
| `research_profile` | 研究方向定义，打分的事实来源，改方向先改它 |
| `keywords` / `enriched_keywords` | 混合检索的查询词 |
| `max_papers` | 检索保留的候选数 = 打分工作量 = **额度消耗的主旋钮** |
| `relevance_threshold` / `quality_threshold` / `combined_threshold` | 进入质量打分 / 进报告的门槛 |
| `carryover.min_relevance` | 进承接池的相关性门槛 |

模型与强度在 `run_radar.sh` 里：Stage 1 `--model sonnet --effort high`（宽而浅的量大活），Stage 2 `--model opus --effort xhigh`（窄而深的精读）。用别名而非具体版本号，自动跟随最新模型。

## 可靠性设计

| 机制 | 防什么 |
|---|---|
| ConditionHost（unit 内） | unit 文件在共享 home，所有节点都会加载——防多节点重复运行 |
| ISO 周守卫 | systemd `Persistent=true` 在节点恢复后补跑造成的同周双跑；`RADAR_FORCE=1` 可强制重跑 |
| 心跳文件（60s 一 touch） | 看门狗判断主节点存活的唯一可靠信号（`claude -p` 缓冲输出，日志 mtime 不可用） |
| 阶段级 timeout（150/120 分钟，2-3 倍典型用时） | 抓挂死，保证脚本必达推送段：精读被杀→降级推送；打分被杀→失败通知+看门狗补跑 |
| flock 并发锁 | 同节点手动运行撞上 timer（注意：多数集群文件系统上 flock 跨节点无效） |
| 密钥走 env 不走 argv | 共享节点上进程参数对所有用户可见（`ps`） |

## 日常操作

```bash
systemctl --user list-timers 'paper-radar*'   # 下次触发时间
tail -50 logs/run_$(date +%F).log             # 当天日志
RADAR_FORCE=1 ./run_radar.sh                  # 本周已有报告仍强制重跑
RADAR_SMOKE_PUSH=1 ./run_radar.sh --smoke     # smoke 并真发一条飞书验证
```

更多（故障排查表、双节点注意事项、额度管理经验）见 `docs/OPERATIONS.md` 与 `memory/`。

## License

个人研究工具，按需取用。
