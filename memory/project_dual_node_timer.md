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

## 2026-09-10 角色轮换：X001 退役，现役 = X002 主 / X003 兜底

Amber 拍板"以后默认用 X002，X001 很容易出问题，兜底用 X003"。背景：09-08 周主跑在 X001 上**根本没启动**（事后发现其 timer 处于抽风状态——LAST 显示刚触发、NEXT n/a、触发后一行日志都写不出来，疑似 /scratch 挂载或 manager 半死；此前 09-01 也是 03:46 才迟到启动）。已改四个 unit 的 ConditionHost（主=loginX002*，兜底=loginX003*）、fallback 脚本与文档的节点名，X003 补开 linger，X001 两 unit 条件封锁+手动压停。**X001 上不要再排任何东西。**

**09-08 兜底也失败了——新失败模式「身份混淆」**：X003（当时还是 X002）看门狗正确接管后，Stage 1 agent 检查系统状态时看到 `.radar.lock` 被持有、`.heartbeat` 在更新，没意识到那是**它自己父进程**的锁和心跳，断定"已有 run 在跑不该重复"，违规挂后台监视器等报告出现，被 600s 上限杀掉，exit 0 无报告。修复：两个 prompt 都加了「You ARE the pipeline run」条款（看到锁/心跳=你自己，永远不许等报告自己出现）。同时 routine_prompt 加了 **catch-up 窗口规则**：最新报告早于 7 天时把 `--days` 拉宽到覆盖缺口，补跑不留数据洞。

- **不要用 `systemctl --user disable` 做单节点停用**——symlink 共享，两个节点一起关。单节点临时停用 `stop`。
- 改 unit 后要在**两个节点分别** `daemon-reload`（manager 是各节点独立的）。
- 选 05:00 做 fallback 时点的依据：主跑历史最长 ~80 分钟，service 超时 2h，05:00 时主跑必然已结束或已死。
