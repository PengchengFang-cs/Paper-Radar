# Paper Radar 服务器操作手册

部署于 Iridis（Southampton HPC），登录节点（现役：主 loginX002 / 兜底 loginX003；loginX001 已于 2026-09-10 退役——timer 抽风、运行在首行日志前即死），用户 `pf2m24`。
迁移完成于 2026-08-04；首次无人值守运行当日成功（1905 篇扫描 → 126 篇入报告，约 80 分钟）。

---

## 1. 架构：为什么长这样

```
loginX002（主节点）: paper-radar.timer  每周二 02:00 BST
loginX003（兜底）  : paper-radar-fallback.timer  每周二 05:00 BST
                     └─ run_radar_fallback.sh:
                        有今日报告 → 静默退出
                        .heartbeat 10 分钟内有更新 → 只发飞书提示，不重复跑
                          （不能看日志 mtime：claude -p 缓冲输出，整个阶段日志纹丝不动；
                           flock 在本集群是节点本地的，跨节点防重只能靠心跳+报告检查）
                        否则 → 飞书通知「X002 失败,开始补跑」→ 跑 run_radar.sh

systemd user timer (linger 两节点均已开启)
  └─ paper-radar.service   ← ConditionHost=loginX002*（unit 在共享 home,所有节点都会加载,靠这行防止重复运行）
       └─ run_radar.sh
            ├─ Stage 1: claude -p routine_prompt.md  --model sonnet --effort high
            │    └─ 按 ~/.claude/skills/paper-radar/SKILL.md 执行：
            │       fetch → retrieve → carryover merge（摘要补抓,分数复用）→ 相关性打分 → 质量打分 → 中文报告 → carryover save
            ├─ Stage 2: claude -p deep_review_prompt.md  --model opus --effort xhigh
            │    └─ ① 风向：五方向各一段（用全量打分论文测趋势）
            │       ② 精读：新增 combined≥9 全池（上限 30，>30 才按方向保底裁剪），
            │          并行子 agent 抓 arXiv 全文写点评，主 agent 统稿 + 汇总 5-10 条 ideas
            │       （Stage 2 失败不影响周报本身，只是没有风向/精读段落）
            ├─ 报告归档为飞书云文档（feishu_docs.py：md 导入 → docx，存入「Paper Radar 周报」文件夹）
            └─ 飞书推送：Stage 2 的 push_digest + 云文档链接（webhook 读 ~/.claude/feishu.json）
```

**模型/强度分工**（2026-08-04 Amber 拍板）：打分是宽而浅的量大活 → Sonnet + high 足够且省额度；深度点评要精读全文、结合热点、给可用 idea，是最吃智力但量极小的活 → Opus + xhigh。别把打分整体换 Opus——额度接近翻倍，边际提升有限。

**排程机制的排除过程**（别再试了，都验证过）：
- `crontab` → PAM 拒绝（`not allowed to access to (crontab) because of pam configuration`）
- `at` → PAM 拒绝
- `scrontab` → `fatal: scrontab is disabled on this cluster`
- `sbatch`/Slurm → 计算节点 **无外网**（curl 到 arxiv/anthropic 全部 exit 7），agent 连不上 API
- ✅ 唯一可行：登录节点 + systemd **user** timer + `loginctl enable-linger`（已开启，登出/重启不掉）

## 2. 文件布局

```
/scratch/pf2m24/paper-radar/        # 项目根（scratch 无自动清理，conda 也在 scratch）
├── CLAUDE.md                       # claude 会话自动加载的工作区说明
├── run_radar.sh                    # 入口脚本（含 --smoke 模式；两阶段：sonnet 打分 + opus 精读）
├── feishu_docs.py                  # 报告 → 飞书云文档归档（凭证在 /scratch/pf2m24/.secrets/）
├── run_radar_fallback.sh           # X003 看门狗：检查 X002 是否出报告，失败则通知+补跑
├── routine_prompt.md               # Stage 1 headless prompt（含无人值守约束）
├── deep_review_prompt.md           # Stage 2 headless prompt（top 论文全文精读点评）
├── config.yaml                     # 研究方向、关键词、阈值、max_papers
├── *.py                            # pipeline 脚本（路径全部相对 SCRIPT_DIR，可移植）
├── legacy/                         # 2026-04 迁移期的一次性脚本，SKILL 不引用，勿在流程中使用
├── output/                         # raw_papers / candidates / relevance / scored / carryover.json
├── reports/                        # report_YYYY-MM-DD.md（中文周报）
├── logs/                           # run_YYYY-MM-DD.log
├── docs/OPERATIONS.md              # 本文件
└── memory/                         # 历史经验（一条一文件，见 memory/MEMORY.md 索引）

~/.claude/skills/paper-radar/SKILL.md    # pipeline 的详细执行规范（Linux 路径版）
~/.claude/feishu.json                    # 飞书 webhook 配置（chmod 600）
~/.config/systemd/user/paper-radar.service      # ConditionHost=loginX002*
~/.config/systemd/user/paper-radar.timer        # 周二 02:00，仅 X002
~/.config/systemd/user/paper-radar-fallback.service   # ConditionHost=loginX003*
~/.config/systemd/user/paper-radar-fallback.timer     # 周二 05:00，仅 X003
```

## 3. 定时任务日常管理

```bash
# 看下次触发时间 + 上次运行
systemctl --user list-timers paper-radar.timer

# 看上次运行状态/退出码
systemctl --user status paper-radar.service

# 手动触发一次完整运行（≈80 分钟，消耗打分 token）
systemctl --user start paper-radar.service

# 暂停/恢复每周自动运行
systemctl --user stop paper-radar.timer      # 本次会话内暂停
systemctl --user disable --now paper-radar.timer   # 彻底停
systemctl --user enable --now paper-radar.timer    # 恢复

# 改了 unit 文件之后必须（注意：两个节点各自 daemon-reload，unit 文件是共享的但 manager 不是）
systemctl --user daemon-reload
ssh loginX003 systemctl --user daemon-reload
```

timer 配置要点：`OnCalendar=Tue *-*-* 02:00:00`、`Persistent=true`（节点当时宕机则恢复后补跑）、`RandomizedDelaySec=600`。

**运行守卫**（都在 `run_radar.sh` 里，2026-08-04 双重审计后定稿）：
- **并发锁**：`flock` on `.radar.lock`——只防同节点（本集群 flock 跨节点不生效，实测验证过）；跨节点防重靠 ISO 周守卫 + 心跳。
- **ISO 周守卫**：当前 ISO 周已有 `report_YYYY-MM-DD.md` 就跳过整轮——防 `Persistent=true` 节点恢复后补跑。按自然周而不是"N 天内"判断，否则周中补跑会吞掉下一个正常周二。**手动强制重跑：`RADAR_FORCE=1 ./run_radar.sh`**。
- **心跳**：运行期间每 60s touch `.heartbeat`，X003 看门狗以此判断 X002 存活（日志 mtime 不可用——claude -p 缓冲输出）。
- **阶段级 timeout**：Stage 1 150min、Stage 2 120min（进程级 `timeout`，取典型用时的 2-3 倍——定位是抓挂死，不是卡正常慢速）。保证脚本自身永远能走到飞书推送段——systemd 的 5h TimeoutStartSec 只是最后兜底，若由它杀掉 cgroup 则推送不会发生。超时被杀的后果：Stage 2 被杀 = 周报降级为无精读版照常推送；Stage 1 被杀 = 立即推失败通知 + 05:00 看门狗在 X003 自动重跑。
- **失败即失败**：claude exit 0 但没产出报告 → 脚本 exit 1，unit 状态如实记为失败。
- **secrets 不进 argv**：webhook 一律走环境变量/curl --config（共享节点上 argv 对所有用户可见）；`.claude/settings.json` 里 deny 了 headless agent 对 credentials/feishu.json 的 Read。
- **保洁**：raw_papers/candidates 等大文件 60 天后自动清理，tmp_pdf 每轮清空。
- smoke 默认不再给飞书发消息（只验证配置可读）；要真发一条用 `RADAR_SMOKE_PUSH=1 ./run_radar.sh --smoke`。

**双节点注意事项**（2026-08-04 双跑事故后的架构）：
- unit 文件和 enable 的 symlink 都在共享 home 里，**每个登录节点的 user manager 都会加载它们**。防重复运行靠的是 unit 里的 `ConditionHost=`，不是 enable/disable。
- 所以**不要用 `systemctl --user disable` 来做「只停这个节点」**——symlink 是共享的，会两个节点一起关。单节点临时停用 `stop`（重启后会回来）。
- fallback 检查在 X003，周二 05:00：X002 已出报告则静默退出；否则飞书通知你之后原地补跑。X002 上脚本失败（exit≠0）时 `run_radar.sh` 自己会立刻推「运行失败」，fallback 覆盖的是 X002 整个节点没跑起来的情况。
- 现役两节点都开了 linger（X003 的是 2026-09-10 补开；X002 的是 2026-08-04 补开）。

## 4. 零成本自检（smoke）

```bash
/scratch/pf2m24/paper-radar/run_radar.sh --smoke
```

验证四件事：claude 在 PATH / radar 环境依赖 import / 一次极小的 headless 往返（几百 token）/ 飞书通道。**不跑 pipeline，不打分**。改动任何脚本后先跑这个。

## 5. 查看结果

```bash
ls -t /scratch/pf2m24/paper-radar/reports/ | head -3
tail -30 /scratch/pf2m24/paper-radar/logs/run_$(date +%F).log
```

飞书：每次运行结束自动推送。成功时优先推 Stage 2 写的 `output/push_digest_YYYY-MM-DD.txt`（≤1200 字符的手机版摘要：统计 + top10 每篇一句话 + 本周最值得试的 idea）；digest 不存在（Stage 2 失败）则回退推报告前 1200 字符。失败时推 exit code + 日志路径。没收到推送 = 运行没发生或脚本没走到推送段，先看日志。

**飞书云文档归档**（2026-08-04 上线）：每周报告经 `feishu_docs.py` 自动导入为云文档，归档在 Amber 云空间的「Paper Radar 周报」文件夹（应用机器人是协作者），推送消息末尾附文档链接。应用凭证在 `/scratch/pf2m24/.secrets/feishu_app.json`（600，Amber 明确要求不放 home；headless agent 已 deny 读取）。链路：tenant_access_token → `drive/v1/medias/upload_all`（parent_type=ccm_import_open）→ `drive/v1/import_tasks`（md→docx，mount 到 folder_token）→ 轮询 ticket 拿 URL。归档失败不阻断推送，只是没链接。

## 6. 配置调整

`config.yaml` 关键旋钮：

| 字段 | 现值 | 作用 |
|---|---|---|
| `max_papers` | 1200 | 检索保留的候选数 = **打分工作量 = 套餐消耗**。想省额度改这个（如 500），代价是召回边缘论文变少 |
| `carryover` | enabled, min_relevance 4 | 承接池由 `carryover.py` 自动管理：**每篇论文最多承接一次**（出现在两期报告后毕业出池），分数复用不重打 |
| `relevance_threshold` | 3 | 进入质量打分的门槛 |
| `combined_threshold` | 9 | 进报告的门槛 |
| `research_profile` | 5 方向 | 打分的事实来源：motion / vla / wam / wm / general（2026-07-21 版） |
| `keywords` | — | 混合检索的查询词 |

改研究方向：改 `research_profile` + `keywords`，SKILL.md 不用动。

## 7. 会议模式（手动）

在项目目录开 claude，说「查 ICLR 2026」等即可，SKILL.md 里有完整流程。**注意**：
- OpenReview 匿名 API 自 2026-07 起被 CAPTCHA 墙挡死（403 ChallengeRequiredError），UA 伪装已失效 → `fetch_conference.py` 匿名模式不可用，详见 `memory/feedback_openreview_captcha.md`
- CVPR 走 CVF open-access 抓取（requests + Chrome UA），详见 `memory/reference_cvpr_cvf_scraping.md`

## 8. 故障排查（都是真实踩过的坑）

| 症状 | 原因 | 处理 |
|---|---|---|
| 日志几十行就结束，exit 0 但无报告 | agent 把命令丢后台就退出，或停下来「问问题」 | `routine_prompt.md` 的约束段就是防这个；若复发，检查 prompt 是否被改动 |
| 运行中途停止 + 日志出现预算/成本讨论 | 有人给 claude 命令加回了 `--max-budget-usd` | 删掉。Max 订阅无美元计费，该 flag 按名义价格拦截 |
| `conda: command not found` | systemd 环境无 conda | 用绝对路径 `/scratch/pf2m24/miniconda3/envs/radar/bin/python` |
| 脚本报 `\r` 相关语法错 | 从 Windows scp 过来的 CRLF | `sed -i 's/\r$//' 文件` |
| carryover 论文在报告里全是质量 3 | carryover 不存 abstract，Stage-2 读不到 | 按 `memory/project_paper_radar_carryover_abstracts.md`：分数直接复用 carryover.json，abstract 从历史 raw_papers/candidates 按 id 找回 |
| timer 没触发 | linger 被关 / unit 没 enable | `loginctl show-user pf2m24 \| grep -i linger` 应为 yes；`systemctl --user is-enabled paper-radar.timer` 应为 enabled |
| 同一周收到两条周报推送 / 日志里两个 hostname | 某节点的 unit 丢了 `ConditionHost=`，或有人在别的节点 `start` 了主 timer | 2026-08-04 双跑事故同款。确认 `paper-radar.service`/`.timer` 里 `ConditionHost=loginX002*` 还在，X003 上只允许 fallback timer 活着 |
| claude 认证过期 | OAuth token 失效 | 交互式跑一次 `claude` 重新登录；认证文件在 `~/.claude/.credentials.json` |
| OpenReview 403 | CAPTCHA 墙（非 UA 问题） | 无匿名解法；保持 `openreview.enabled: false` |

## 9. 在服务器上和 Claude 协作

```bash
tmux new -s claude        # 国内 ssh 到英国易断线，一定套 tmux
cd /scratch/pf2m24/paper-radar
claude                    # 本目录的 CLAUDE.md 自动加载
# 断线后：tmux attach -t claude
```

- 服务器 Claude Code 目前只有 `paper-radar` 一个 skill（`~/.claude/skills/`）。Codex 的 83 个 skill 在 `~/.codex/skills/`，两者互不相通。
- 每周额度重置后再做大扫描；单次周报打分 1200 篇是套餐内可承受的常规操作。
