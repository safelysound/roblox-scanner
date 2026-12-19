#!/usr/bin/env bash
# Two bounded attempts, no delay: <=9 seconds including kill grace, vs old <=12.
set -uo pipefail
args=("$@")
# Only known read commands; never replay pushes or working-tree operations.
if [ "${1:-}" = '-C' ]; then
  [ "$#" -ge 3 ] || exit 64
  shift 2
fi
case "${1:-}" in fetch|ls-remote) ;; *) echo 'Unsupported Git read command' >&2; exit 64 ;; esac
OUTPUT=$(mktemp) || exit 1
trap 'rm -f "$OUTPUT"' EXIT
for attempt in 1 2; do
  rc=0
  timeout --kill-after=0.5s 4s git "${args[@]}" > "$OUTPUT" || rc=$?
  case "$rc" in
    0) cat "$OUTPUT"; exit 0 ;;
    2) exit 2 ;; # ls-remote --exit-code: authoritative absence, not a failure to retry
    124|128|137) ;; # timeout/transport errors; one retry, no new credential or endpoint
    *) exit "$rc" ;;
  esac
done
exit "$rc"
