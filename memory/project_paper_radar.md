---
name: project_paper_radar
description: Paper Radar pipeline — 服务器部署事实（Iridis /scratch/pf2m24/paper-radar，systemd user timer）
type: project
---
多阶段论文发现 pipeline。**2026-08-04 起权威部署在本服务器** `/scratch/pf2m24/paper-radar`；Windows 本地版（F:\Projects\Research\paper-radar）已停用其排程，仅作备份。

**部署事实：**
- 排程：systemd user timer `paper-radar.timer`，每周二 02:00 BST + linger（crontab/at/scrontab 均被集群禁用；计算节点无外网 → 必须登录节点）
- 入口：`run_radar.sh` → `claude -p` headless（Sonnet）。**无 `--max-budget-usd`**：Max 订阅 OAuth 无美元计费，该 flag 曾按名义价格把测试跑拦断在半路。`--smoke` 模式做零成本管道自检
- `routine_prompt.md` 含无人值守铁律：禁提问、禁后台化命令、必须产出报告 —— 每条都对应一次真实失败
- Python：`/scratch/pf2m24/miniconda3/envs/radar/bin/python`（radar env，py3.11），**不用 `conda run`**（systemd 下 conda 不在 PATH）
- Skill：`~/.claude/skills/paper-radar/SKILL.md`（Linux 路径版）
- 飞书：`~/.claude/feishu.json`（mode push），运行后自动推送摘要，已验证可达

**Pipeline：** fetch_papers.py（arXiv raw）→ retrieve.py（BM25+TF-IDF+RRF）→ carryover.py merge → Claude 相关性打分 → 质量打分 → 中文报告 → carryover save。`config.yaml` 的 `max_papers`（1200）是套餐额度的主控旋钮。OpenReview 已禁用（见 [[feedback_openreview_captcha]]）。

**首次无人值守运行 2026-08-04：** 1905 篇扫描 → 126 篇入报告，约 80 分钟，飞书推送成功。
