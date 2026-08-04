# 双节点 timer 架构：X001 主跑 + X002 看门狗兜底（2026-08-04）

## 事故

2026-08-04 周报跑了**两次**（loginX001 02:01 起、loginX002 02:07 起），飞书推送两条且结论不同（65 vs 126 篇），后者覆盖了前者的报告，额度双倍消耗。根因：systemd user unit 文件和 enable 的 symlink 都在 NFS 共享 home（`~/.config/systemd/user/`）里，**任何登录节点的 user manager 起来都会加载并触发 timer**；当时 X002 上有残留 session 把 manager 撑活了。

## 现行架构

- `paper-radar.service` / `.timer` 加了 `ConditionHost=loginX001*` → 只在 X001 执行。
- 新增 `paper-radar-fallback.service` / `.timer`（`ConditionHost=loginX002*`，周二 05:00 + ≤5min 抖动）→ 跑 `run_radar_fallback.sh`：
  1. 今日报告已存在 → 静默退出；
  2. 今日日志 30 分钟内有更新（X001 迟跑但活着）→ 只发飞书提示，不重复跑；
  3. 否则 → 飞书通知「X001 失败，X002 补跑」→ `exec run_radar.sh`。
- X001 上脚本自身失败（exit≠0）时 `run_radar.sh` 会立刻推「运行失败」；fallback 覆盖的是 X001 节点整个没跑的情况。
- 两节点 linger 均已开启（X002 的是 2026-08-04 补开）。

## 第二层防护（2026-08-04 补，同日独立审计后修正）

`Persistent=true` 有残余风险：X001 宕机周 → X002 兜底出报告 → X001 恢复时 systemd 补跑错过的触发 → 同周第二次全量运行。防护（`run_radar.sh` 开头）：**ISO 周守卫**（本自然周已有 `report_????-??-??.md` 即跳过；最初做成"4 天内"被审计打回——周中补跑会吞掉下个正常周二）+ `flock`（**仅同节点**——实测本集群 flock 跨节点不相干）+ **心跳文件 `.heartbeat`**（每 60s touch；X002 看门狗以此判存活。最初用日志 mtime 被审计打回——`claude -p` 缓冲输出，整阶段日志 mtime 冻结，会导致慢周被误判死亡而并发双跑）。阶段级 timeout（110/60min）保证脚本必达推送段，systemd 4h 只兜底。

## 坑

- **不要用 `systemctl --user disable` 做单节点停用**——symlink 共享，两个节点一起关。单节点临时停用 `stop`。
- 改 unit 后要在**两个节点分别** `daemon-reload`（manager 是各节点独立的）。
- 选 05:00 做 fallback 时点的依据：主跑历史最长 ~80 分钟，service 超时 2h，05:00 时主跑必然已结束或已死。
