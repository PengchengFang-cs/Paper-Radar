#!/usr/bin/env bash
# ============================================================
#  Paper Radar - weekly arXiv scan (Iridis login node)
#
#  Scheduled by a systemd *user* timer, because this cluste
#  blocks every other mechanism:
#    crontab  -> PAM denied
#    at       -> PAM denied
#    scrontab -> disabled cluster-wide
#    sbatch   -> compute nodes have no outbound internet
#  Login node + systemd user timer + linger is the only path.
# ============================================================

set -uo pipefail

RADAR_DIR=/scratch/pf2m24/paper-radar
RADAR_PY="/scratch/pf2m24/miniconda3/envs/radar/bin/python"
LOG_DIR="$RADAR_DIR/logs"
TODAY="$(date +%F)"
LOG="$LOG_DIR/run_${TODAY}.log"

mkdir -p "$LOG_DIR"

# systemd user services start with a minimal PATH; claude and node must be added
# explicitly. Resolve the newest installed node instead of pinning a version.
NODE_BIN="$(ls -d "$HOME"/.nvm/versions/node/*/bin 2>/dev/null | sort -V | tail -1)"
export PATH="$HOME/.local/bin${NODE_BIN:+:$NODE_BIN}:/usr/local/bin:/usr/bin:/bin"

cd "$RADAR_DIR" || exit 1

# ------------------------------------------------------------
# Smoke mode: verify the plumbing without running the pipeline.
#   ./run_radar.sh --smoke
# Checks binaries, the radar interpreter, a minimal headless
# Claude round-trip, and the Feishu channel. Costs a few hundred
# tokens total — nothing compared to a real scoring run.
# ------------------------------------------------------------
if [[ "${1:-}" == "--smoke" ]]; then
  echo "--- claude binary ---"
  command -v claude || { echo "FAIL: claude not on PATH"; exit 1; }
  claude --version

  echo "--- radar interpreter ---"
  "$RADAR_PY" -c "import arxiv, rank_bm25, sklearn, yaml; print('deps OK')" \
    || { echo "FAIL: radar env broken"; exit 1; }

  echo "--- headless round-trip (sonnet, scoring stage) ---"
  REPLY_TEXT="$(claude -p 'Reply with exactly: RADAR_OK — nothing else.' \
      --dangerously-skip-permissions --model sonnet --effort high 2>&1)"
  echo "claude replied: $REPLY_TEXT"
  [[ "$REPLY_TEXT" == *RADAR_OK* ]] || { echo "FAIL: unexpected reply"; exit 1; }

  echo "--- headless round-trip (opus, deep-review stage) ---"
  REPLY_OPUS="$(claude -p 'Reply with exactly: RADAR_OK — nothing else.' \
      --dangerously-skip-permissions --model opus --effort high 2>&1)"
  echo "claude replied: $REPLY_OPUS"
  [[ "$REPLY_OPUS" == *RADAR_OK* ]] || { echo "FAIL: opus channel broken"; exit 1; }

  echo "--- feishu cloud-doc app ---"
  if [[ -f /scratch/pf2m24/.secrets/feishu_app.json ]]; then
    "$RADAR_PY" "$RADAR_DIR/feishu_docs.py" token-check \
      || { echo "FAIL: feishu app token"; exit 1; }
  else
    echo "no feishu_app.json — doc archiving disabled"
  fi

  echo "--- feishu channel ---"
  if [[ -f "$HOME/.claude/feishu.json" ]]; then
    SMOKE_WEBHOOK="$("$RADAR_PY" -c "import json;print(json.load(open('$HOME/.claude/feishu.json'))['webhook_url'])" 2>/dev/null)"
    [[ -n "$SMOKE_WEBHOOK" ]] || { echo "FAIL: feishu.json unreadable"; exit 1; }
    if [[ "${RADAR_SMOKE_PUSH:-0}" == "1" ]]; then
      # URL via curl config on stdin — keeps it out of argv (world-readable
      # via ps on this shared login node)
      printf 'url = "%s"\n' "$SMOKE_WEBHOOK" | \
        curl -s -X POST -H "Content-Type: application/json" --max-time 20 \
          -d '{"msg_type":"text","content":{"text":"Paper Radar smoke test — plumbing OK."}}' \
          --config -
      echo ""
    else
      echo "webhook config OK (push skipped — set RADAR_SMOKE_PUSH=1 to actually send)"
    fi
  else
    echo "no feishu.json — skipped"
  fi

  echo "SMOKE TEST PASSED"
  exit 0
fi

# ------------------------------------------------------------
# Concurrency lock: a manual run colliding with the timer (same node)
# would have two agents writing the same output files.
# ------------------------------------------------------------
exec 9>"$RADAR_DIR/.radar.lock"
if ! flock -n 9; then
  echo "[$(date -Is)] Another radar run is already in progress on this node; exiting." >> "$LOG"
  exit 0
fi

# ------------------------------------------------------------
# Freshness guard: Persistent=true fires a catch-up run when a node
# recovers days after its missed trigger — but by then the X002 fallback
# has usually already produced this week's report, and the catch-up
# would be a full duplicate run (quota + duplicate push). Skip when a
# report for the CURRENT ISO WEEK already exists (calendar-week check,
# not a rolling age window: a mid-week catch-up must not eat the next
# Tuesday's legitimate run). RADAR_FORCE=1 overrides for manual runs.
# ------------------------------------------------------------
if [[ "${RADAR_FORCE:-0}" != "1" ]]; then
  LATEST_REPORT="$(ls -t "$RADAR_DIR"/reports/report_????-??-??.md 2>/dev/null | head -1)"
  if [[ -n "$LATEST_REPORT" ]]; then
    LATEST_DATE="$(basename "$LATEST_REPORT" .md)"
    LATEST_DATE="${LATEST_DATE#report_}"
    if [[ "$(date -d "$LATEST_DATE" +%G-%V 2>/dev/null)" == "$(date +%G-%V)" ]]; then
      echo "[$(date -Is)] Freshness guard: $(basename "$LATEST_REPORT") is from the current ISO week — skipping run (RADAR_FORCE=1 to override)." >> "$LOG"
      exit 0
    fi
  fi
fi

# ------------------------------------------------------------
# Heartbeat for the X002 watchdog. `claude -p` buffers its output, so the
# log's mtime freezes for an entire stage (60-80+ min) — it is NOT a
# liveness signal. This file is touched every 60s while the run lives and
# goes stale within a minute of any death (incl. cgroup kill).
# ------------------------------------------------------------
HEARTBEAT="$RADAR_DIR/.heartbeat"
touch "$HEARTBEAT"
( while sleep 60; do touch "$HEARTBEAT"; done ) &
HB_PID=$!
trap 'kill "$HB_PID" 2>/dev/null' EXIT

{
  echo "============================================"
  echo "[$(date -Is)] Paper Radar starting on $(hostname)"
  echo "============================================"
} >> "$LOG"

# NOTE: deliberately no --max-budget-usd. Auth here is a Claude Max
# subscription (claudeAiOauth, subscriptionType=max), so there is no
# dollar billing to guard against. The flag only enforces a notional
# list-price figure, and a $1 cap aborted the 2026-07-29 test run
# mid-pipeline. Plan quota is the real constraint; it is managed by
# max_papers in config.yaml, not by this flag.
#
# Two-stage model split (Amber's call, 2026-08-04):
#   Stage 1  sonnet + high   — orchestration + 1600-paper scoring (wide, shallow)
#   Stage 2  opus + xhigh    — full-text deep review of the whole new-paper pool, cap 30 (narrow, deep)
# In-script timeouts exist to catch HANGS, not to cap slow-but-healthy
# runs — hence 2-3x the typical duration (scoring: 40-80 min observed,
# cap 150; deep review: 40-70 min expected, cap 120). They guarantee the
# script always reaches the Feishu push at the end — without them a hung
# stage gets the whole cgroup SIGKILLed by systemd and the push never
# happens (a silent no-report week). Both caps must sum below the systemd
# TimeoutStartSec backstop (18000s).
timeout 9000 claude -p "$(cat "$RADAR_DIR/routine_prompt.md")" \
  --dangerously-skip-permissions \
  --model sonnet \
  --effort high \
  >> "$LOG" 2>&1
STATUS=$?

REPORT="$RADAR_DIR/reports/report_${TODAY}.md"
DOC_URL=""

if [[ $STATUS -eq 0 && -f "$REPORT" ]]; then
  echo "[$(date -Is)] Pipeline completed. Report: $REPORT" >> "$LOG"

  # Stage 2: deep review. A failure here must not fail the run — the
  # Stage-1 report is already a complete weekly deliverable.
  echo "[$(date -Is)] Deep review starting (opus, xhigh)" >> "$LOG"
  timeout 7200 claude -p "$(cat "$RADAR_DIR/deep_review_prompt.md")" \
    --dangerously-skip-permissions \
    --model opus \
    --effort xhigh \
    >> "$LOG" 2>&1
  DEEP_STATUS=$?
  if [[ $DEEP_STATUS -eq 0 ]]; then
    echo "[$(date -Is)] Deep review completed." >> "$LOG"
  else
    echo "[$(date -Is)] Deep review FAILED (exit=$DEEP_STATUS); report ships with Stage-1 commentary only" >> "$LOG"
  fi

  # Archive the finished report as a Feishu cloud doc; the URL rides on the
  # push. Failure here is non-fatal — the push just goes without a link.
  if [[ -f /scratch/pf2m24/.secrets/feishu_app.json ]]; then
    DOC_URL="$(timeout 300 "$RADAR_PY" "$RADAR_DIR/feishu_docs.py" upload \
        --report "$REPORT" --title "Paper Radar 周报 ${TODAY}" 2>>"$LOG" | tail -1)"
    if [[ "$DOC_URL" == https://* ]]; then
      echo "[$(date -Is)] Report archived to Feishu doc: $DOC_URL" >> "$LOG"
    else
      echo "[$(date -Is)] Feishu doc archive failed; push goes without link" >> "$LOG"
      DOC_URL=""
    fi
  fi
else
  echo "[$(date -Is)] Pipeline FAILED (exit=$STATUS, report=$([[ -f "$REPORT" ]] && echo present || echo missing))" >> "$LOG"
fi

# ------------------------------------------------------------
# Optional Feishu push. Completely inert unless ~/.claude/feishu.json
# exists with {"mode":"push","webhook_url":"..."}.
# ------------------------------------------------------------
FEISHU_CFG="$HOME/.claude/feishu.json"
if [[ -f "$FEISHU_CFG" ]]; then
  WEBHOOK="$("$RADAR_PY" -c "
import json
try:
    d = json.load(open('$FEISHU_CFG'))
    print(d.get('webhook_url','') if d.get('mode') == 'push' else '')
except Exception:
    print('')
" 2>/dev/null)"

  if [[ -n "$WEBHOOK" ]]; then
    if [[ $STATUS -eq 0 && -f "$REPORT" ]]; then
      TITLE="Paper Radar 周报 ${TODAY}"
      DIGEST="$RADAR_DIR/output/push_digest_${TODAY}.txt"
      if [[ -s "$DIGEST" ]]; then
        # Stage 2 writes a phone-sized digest; prefer it over raw truncation
        BODY="$(cat "$DIGEST")"
      else
        # Fallback: first ~1200 chars, cut on a character boundary —
        # head -c can split a multi-byte UTF-8 char and corrupt the push
        BODY="$("$RADAR_PY" -c "print(open('$REPORT', encoding='utf-8', errors='ignore').read()[:1200])")"
      fi
    else
      TITLE="Paper Radar 运行失败 ${TODAY}"
      BODY="Pipeline 失败 (exit=$STATUS)。日志: $LOG"
    fi

    # Webhook via env, not argv — argv is world-readable via ps on a
    # shared login node, and the URL is the only auth on this channel.
    FEISHU_WEBHOOK="$WEBHOOK" RADAR_DOC_URL="$DOC_URL" \
      "$RADAR_PY" - "$TITLE" "$BODY" <<'PY' >> "$LOG" 2>&1
import json, os, sys, urllib.request
webhook = os.environ["FEISHU_WEBHOOK"]
title, body = sys.argv[1], sys.argv[2]
body = body[:6000]  # Feishu post size safety — a runaway digest must not kill the push (digest target is 3000-4000 chars)
content = [[{"tag": "text", "text": body}]]
doc_url = os.environ.get("RADAR_DOC_URL", "")
if doc_url:
    content.append([{"tag": "a", "text": "📄 查看完整报告（飞书云文档）", "href": doc_url}])
payload = {
    "msg_type": "post",
    "content": {"post": {"zh_cn": {"title": title, "content": content}}},
}
req = urllib.request.Request(
    webhook, data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"})
try:
    print("[feishu]", urllib.request.urlopen(req, timeout=15).read().decode()[:200])
except Exception as exc:
    print("[feishu] push failed:", exc)
PY
  fi
fi

# ------------------------------------------------------------
# Housekeeping: bulky per-week artifacts expire after ~2 months
# (scored/relevance jsons and reports are small and kept forever);
# scratch tmp always cleared even when Stage 2 failed mid-way.
# ------------------------------------------------------------
find "$RADAR_DIR/output" -maxdepth 1 \
  \( -name 'raw_papers_*.json' -o -name 'candidates_*.json' -o -name 'openreview_*.json' \) \
  -mtime +60 -delete 2>/dev/null
find "$RADAR_DIR/output" -maxdepth 1 \
  \( -name 'quality_chunk_*' -o -name 'section_*' \) -mtime +7 -delete 2>/dev/null
rm -rf "$RADAR_DIR/output/tmp_pdf" 2>/dev/null

# A zero exit with no report is still a failed week — reflect it in the
# unit status instead of recording success.
if [[ $STATUS -eq 0 && ! -f "$REPORT" ]]; then
  exit 1
fi
exit $STATUS
