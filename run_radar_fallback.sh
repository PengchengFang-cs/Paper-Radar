#!/usr/bin/env bash
# ============================================================
#  Paper Radar - fallback watchdog (loginX003)
#
#  Fired by paper-radar-fallback.timer every Tuesday 05:00,
#  three hours after the primary run starts on loginX002.
#
#    report for today exists  -> primary succeeded, exit silently
#    today's log still moving -> primary still running, notify, no re-run
#    otherwise                -> notify via Feishu, run the pipeline here
#
#  The full-run branch reuses run_radar.sh unchanged, so the report,
#  log and summary push behave exactly like a primary run.
# ============================================================

set -uo pipefail

RADAR_DIR=/scratch/pf2m24/paper-radar
RADAR_PY="/scratch/pf2m24/miniconda3/envs/radar/bin/python"
TODAY="$(date +%F)"
REPORT="$RADAR_DIR/reports/report_${TODAY}.md"
LOG="$RADAR_DIR/logs/run_${TODAY}.log"

feishu_notify() {  # $1 = title, $2 = body
  local cfg="$HOME/.claude/feishu.json" webhook
  [[ -f "$cfg" ]] || return 0
  webhook="$("$RADAR_PY" -c "
import json
try:
    d = json.load(open('$cfg'))
    print(d.get('webhook_url','') if d.get('mode') == 'push' else '')
except Exception:
    print('')
" 2>/dev/null)"
  [[ -n "$webhook" ]] || return 0
  # Webhook via env, not argv — argv is world-readable via ps on a shared node
  FEISHU_WEBHOOK="$webhook" "$RADAR_PY" - "$1" "$2" <<'PY'
import json, os, sys, urllib.request
webhook = os.environ["FEISHU_WEBHOOK"]
title, body = sys.argv[1], sys.argv[2]
payload = {
    "msg_type": "post",
    "content": {"post": {"zh_cn": {"title": title,
                                   "content": [[{"tag": "text", "text": body}]]}}},
}
req = urllib.request.Request(
    webhook, data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"})
try:
    print("[feishu]", urllib.request.urlopen(req, timeout=15).read().decode()[:200])
except Exception as exc:
    print("[feishu] push failed:", exc)
PY
}

# Primary already delivered this ISO week's report — nothing to do.
# Same calendar-week semantics as run_radar.sh's freshness guard: a
# Persistent catch-up firing on a non-Tuesday must not raise a false
# takeover alarm when the week's report already exists under another date.
LATEST_REPORT="$(ls -t "$RADAR_DIR"/reports/report_????-??-??.md 2>/dev/null | head -1)"
if [[ -n "$LATEST_REPORT" ]]; then
  LATEST_DATE="$(basename "$LATEST_REPORT" .md)"
  LATEST_DATE="${LATEST_DATE#report_}"
  if [[ "$(date -d "$LATEST_DATE" +%G-%V 2>/dev/null)" == "$(date +%G-%V)" ]]; then
    echo "[$(date -Is)] fallback: this ISO week's report present ($(basename "$LATEST_REPORT")), primary OK, exiting."
    exit 0
  fi
fi

# Heartbeat fresh — primary is alive and still working (the log mtime is
# NOT a liveness signal: `claude -p` buffers output, freezing the log for
# an entire 60-80 min stage). run_radar.sh touches .heartbeat every 60s;
# 10 min of slack absorbs NFS attribute-cache lag between nodes.
# Re-running now would recreate the 2026-08-04 double-run, so only notify.
# If the primary later dies without a report, its own in-script stage
# timeouts guarantee it reaches the failure push itself.
if [[ -f "$RADAR_DIR/.heartbeat" && -n "$(find "$RADAR_DIR/.heartbeat" -mmin -10 2>/dev/null)" ]]; then
  echo "[$(date -Is)] fallback: primary heartbeat is fresh, not re-running."
  feishu_notify "Paper Radar 提示 ${TODAY}" \
    "主节点 loginX002 的运行仍在进行中（心跳正常），loginX003 不重复运行。若其最终失败，主节点会自行推送失败通知。"
  exit 0
fi

# Primary failed or never started — announce, then run the pipeline here.
echo "[$(date -Is)] fallback: no report and no active run, taking over on $(hostname)."
feishu_notify "Paper Radar 故障转移 ${TODAY}" \
  "主节点 loginX002 未产出本周报告（可能宕机或运行失败），loginX003 开始补跑。完成或失败后会另行推送。"

exec "$RADAR_DIR/run_radar.sh"
