# Paper Radar — Claude 工作区说明（Iridis 服务器）

这是 Amber 的 arXiv 论文周报 pipeline 的**权威部署**。Windows 本地版已停用（2026-08，Amber 回国后无法使用本地 Claude）。你在这个目录下的任务通常是：排查周报运行问题、调整配置、手动补跑、或按需扫描会议论文。

## 沟通约定

- **用中文交流**，技术术语保留英文。
- Amber 是机器人学研究者（VLA / World-Action Models 方向），偏好实用、能跑通的方案。
- 用户已决定的事不要反复质疑；给建议一次即可，用户 dismiss 后直接执行。

## 关键事实（先读这个，别重新探索）

| 项 | 值 |
|---|---|
| 项目根目录 | `/scratch/pf2m24/paper-radar` |
| Python 解释器 | `/scratch/pf2m24/miniconda3/envs/radar/bin/python` — **永远用绝对路径，不要用 `conda run`**（systemd 下 conda 不在 PATH） |
| 定时任务 | systemd **user** timer `paper-radar.timer`，每周二 02:00 BST（+ ≤10min 抖动），**只在 loginX002 跑**（unit 里 `ConditionHost=loginX002*`）。loginX001 已于 2026-09-10 退役（timer 抽风、运行在首行日志前即死），两 unit 在其上条件封锁 |
| 故障兜底 | loginX003 上 `paper-radar-fallback.timer` 周二 05:00 跑 `run_radar_fallback.sh`：X002 已出报告→静默退出；心跳新鲜→只提示；否则飞书通知+X003 补跑。**别用 `disable` 停单节点 timer**（symlink 共享，会全关），临时停用 `stop` |
| 为什么用 systemd | 本集群 crontab/at 被 PAM 禁用、scrontab 集群级禁用、计算节点无外网 → 只能登录节点 + user timer + linger |
| 运行入口 | `run_radar.sh`（完整 pipeline）/ `run_radar.sh --smoke`（零成本管道自检） |
| 模型分工 | Stage 1 打分：**sonnet + `--effort high`**；Stage 2 风向+深度点评（新增池**全池精读，上限 30**，并行子 agent）：**opus + `--effort xhigh`**。打分别升 Opus——额度近翻倍、边际提升有限 |
| Agent prompt | Stage 1：`routine_prompt.md`；Stage 2：`deep_review_prompt.md` — headless 约束都写在里面（禁提问、禁后台化、必须产出报告） |
| Carryover 规则 | 摘要必须齐全：历史文件找回→arXiv 补抓（SKILL.md Step 3，MANDATORY）；分数复用不重打；**每篇最多承接一次**（两期报告后自动毕业出池，carryover.py 处理） |
| 运行守卫 | flock（仅同节点）+ ISO 周守卫（本周已有报告则跳过）+ 心跳文件 `.heartbeat`（X003 看门狗的存活依据，日志 mtime 不可用）+ 阶段级 timeout（150min/120min，2-3 倍典型用时，只为抓挂死；保证必达推送段）。强制重跑：`RADAR_FORCE=1`；smoke 真发消息：`RADAR_SMOKE_PUSH=1` |
| Skill | `~/.claude/skills/paper-radar/SKILL.md`（Linux 路径版） |
| 报告输出 | `reports/report_YYYY-MM-DD.md`（中文） |
| 日志 | `logs/run_YYYY-MM-DD.log` |
| 飞书推送 | webhook 在 `~/.claude/feishu.json`；推送内容 = Stage 2 的 push_digest + 云文档链接 |
| 飞书云文档 | 每周报告自动归档到「Paper Radar 周报」文件夹（`feishu_docs.py`）。**应用凭证在 `/scratch/pf2m24/.secrets/feishu_app.json`**（Amber 要求不放 home；agent 被 deny 读取，勿绕过） |
| 认证 | Claude Max 订阅 OAuth（无按量计费）。**不要加 `--max-budget-usd`** — 它按名义 list price 拦截，曾把测试跑断在半路 |
| 额度杠杆 | `config.yaml` 的 `max_papers`（现 1200）决定打分量，是控制套餐消耗的唯一正确旋钮 |

## 详细文档

- 完整操作手册（含故障排查）：`docs/OPERATIONS.md`
- 历史经验与坑：`memory/` 目录（每个文件一条，有索引 `memory/MEMORY.md`）

## 修改守则

- 改 `run_radar.sh` / `routine_prompt.md` / SKILL.md 后，跑一次 `./run_radar.sh --smoke` 验证管道。
- 改 systemd unit（`~/.config/systemd/user/paper-radar.*`）后必须 `systemctl --user daemon-reload`。
- `config.yaml` 的 `research_profile` 是打分的事实来源；方向定义变了先改它。
- 登录节点只做轻活：网络抓取 + 打分没问题，别在这里跑 GPU/重计算。
