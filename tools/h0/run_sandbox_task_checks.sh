#!/usr/bin/env bash
# Run the task-specific SANDBOX checks that exist today and record evidence-shaped metadata per task.
#
# Output: docs/h0/evidence/sandbox_tasks/<TASK>.log and docs/h0/evidence/sandbox_tasks/RUNS.json
# Every record is AI-run, synthetic sandbox evidence: "gate_evidence": false. It cannot satisfy T00 or any gate,
# and it carries no owner/reviewer (those stay HELD until H0 names them). Backend checks use the throwaway
# Postgres started by ./dev.sh (never bn_sandbox_dev). The integration check reads the running sandbox stack.
#
# Usage (repo root):  bash tools/h0/run_sandbox_task_checks.sh [TASK_ID ...]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="$ROOT/docs/h0/evidence/sandbox_tasks"
mkdir -p "$OUT"
cd "$ROOT"

# task_id|argv (space-separated, no shell metacharacters; run from repo root)
CHECKS=(
  "T02|bash dev.sh sandbox guard-check"
  "T03|bash dev.sh test backend src/brain_nexus/tests/test_cb_execution.py"
  "T04|bash dev.sh test contracts"
  "T05|bash dev.sh test backend src/brain_nexus/tests/test_memory.py src/brain_nexus/tests/test_db_safety.py"
  "T06|bash dev.sh test backend src/brain_nexus/tests/test_cb_registry.py src/brain_nexus/tests/test_cb_skills.py src/brain_nexus/tests/test_cb_planner.py"
  "T07|bash dev.sh test backend src/brain_nexus/tests/test_publishing.py"
  "T08|bash dev.sh test backend src/brain_nexus/tests/test_cb_api.py"
  "T11|bash dev.sh test backend src/brain_nexus/tests/test_workflow.py"
  "T15|bash dev.sh test backend src/brain_nexus/tests/test_sandbox_api.py"
  "T22|bash dev.sh test backend src/brain_nexus/tests/test_watchdog.py"
  "T29|bash dev.sh test backend src/brain_nexus/tests/test_provider_gateway.py"
  "T42|bash dev.sh test backend src/brain_nexus/tests/test_rls.py src/brain_nexus/tests/test_api_authz.py"
  "T44|bash dev.sh test frontend"
  "T45|bash dev.sh test integration"
)

want=" ${*:-} "
sha="$(git rev-parse HEAD)"
dirty="$(git status --porcelain | wc -l | tr -d ' ')"
records=()
for row in "${CHECKS[@]}"; do
  task="${row%%|*}"; cmd="${row#*|}"
  if [ "$want" != "  " ] && [[ "$want" != *" $task "* ]]; then continue; fi
  log="$OUT/$task.log"
  start="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "[h0] $task: $cmd"
  set +e
  # shellcheck disable=SC2086 # argv is intentionally word-split (no metacharacters by construction)
  $cmd >"$log" 2>&1
  code=$?
  set -e
  end="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  # strip ANSI colour codes so the stored log (and its digest) is plain text
  sed -i 's/\x1b\[[0-9;]*m//g' "$log"
  digest="$(sha256sum "$log" | cut -d' ' -f1)"
  summary="$(grep -E '[0-9]+ (passed|failed)|^ok$|REFUSED' "$log" | tail -1 | tr -d '"\\' || true)"
  argv_json="$(printf '%s\n' $cmd | sed 's/.*/"&"/' | paste -sd, -)"
  records+=("{\"task_id\":\"$task\",\"cwd\":\".\",\"argv\":[$argv_json],\"started_at\":\"$start\",\"finished_at\":\"$end\",\"exit_code\":$code,\"summary\":\"$summary\",\"artifact_path\":\"docs/h0/evidence/sandbox_tasks/$task.log\",\"sha256\":\"$digest\"}")
  echo "[h0] $task exit=$code $summary"
done

{
  echo "{"
  echo "  \"kind\": \"SANDBOX_TASK_CHECK_RUNS\","
  echo "  \"source\": \"AI_RUN_SANDBOX\", \"synthetic\": true, \"gate_evidence\": false,"
  echo "  \"note\": \"Pre-T00 sandbox prototype checks (ADR-0021). No owner/reviewer: HELD until H0 assignment. Not PRIVATE_ACTUAL evidence; cannot satisfy any QA501 leaf or gate.\","
  echo "  \"git_head\": \"$sha\", \"uncommitted_paths_at_run\": $dirty,"
  echo "  \"runs\": ["
  n=${#records[@]}
  for i in "${!records[@]}"; do
    sep=","; [ "$i" -eq $((n - 1)) ] && sep=""
    echo "    ${records[$i]}$sep"
  done
  echo "  ]"
  echo "}"
} >"$OUT/RUNS.json"
echo "[h0] wrote docs/h0/evidence/sandbox_tasks/RUNS.json"
