#!/usr/bin/env bash
# Durable, resumable record of one long test run (Mission 40 recovery).
#
#   tools/sandbox/run_suite_logged.sh LOG_FILE [--] ./dev.sh test backend [pytest args...]
#
# Writes to LOG_FILE (append-only for the whole run):
#   * a header: start time (UTC), checkout path, git revision + dirty flag, CI ports, Docker volume counts
#   * the full command output (pytest progress lines show [done/total] with -o console_output_style=count)
#   * a footer: end time, exit code, elapsed seconds, Docker volume counts after (leak check)
# A sidecar LOG_FILE.status holds one line (RUNNING / EXIT=<code>) so another session can tell whether the run
# finished without parsing the log. Nothing here prints a secret: the wrapped command must not either.
set -u
log="${1:?usage: run_suite_logged.sh LOG_FILE [--] CMD...}"; shift
[ "${1:-}" = "--" ] && shift
[ $# -gt 0 ] || { echo "no command given" >&2; exit 2; }
mkdir -p "$(dirname "$log")"
vols() { printf 'total=%s dangling=%s' "$(docker volume ls -q 2>/dev/null | wc -l | tr -d ' ')" \
  "$(docker volume ls -qf dangling=true 2>/dev/null | wc -l | tr -d ' ')"; }
start=$(date +%s)
{
  echo "=== RUN START $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "checkout: $(pwd)"
  echo "git: $(git rev-parse --short HEAD 2>/dev/null) dirty=$([ -n "$(git status --porcelain 2>/dev/null)" ] && echo yes || echo no)"
  echo "ports: BN_CI_PG_PORT=${BN_CI_PG_PORT:-55432} BN_CI_TEMPORAL_PORT=${BN_CI_TEMPORAL_PORT:-57233}"
  echo "volumes before: $(vols)"
  echo "command: $*"
  echo "==="
} >>"$log"
echo "RUNNING since $(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$log.status"
"$@" >>"$log" 2>&1
rc=$?
end=$(date +%s)
{
  echo "=== RUN END $(date -u +%Y-%m-%dT%H:%M:%SZ) exit=$rc elapsed_s=$((end - start))"
  echo "volumes after: $(vols)"
} >>"$log"
echo "EXIT=$rc elapsed_s=$((end - start)) ended $(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$log.status"
exit $rc
