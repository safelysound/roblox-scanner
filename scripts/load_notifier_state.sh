#!/usr/bin/env bash
# Caller bounds the whole script; individual network operations have shorter caps.
set -euo pipefail
: "${STATE_KEY:?}" "${ID:?}" "${GITHUB_OUTPUT:?}"
READ_GIT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/retry_git_read.sh"
mkdir -p state
FILE="state/notifier_${STATE_KEY}.json"
rm -f "$FILE" "$FILE.tmp"
trap 'rm -f "$FILE.tmp"' EXIT
probe() {
  local rc=0
  bash "$READ_GIT" ls-remote --exit-code --heads origin "refs/heads/$1" >/dev/null || rc=$?
  case "$rc" in
    0) return 0 ;;
    2) return 2 ;;
    *) echo "::error::Notifier state unavailable; skipping this invocation without replacing saved history" >&2; exit 1 ;;
  esac
}
load() {
  bash "$READ_GIT" fetch -q --depth=1 origin "refs/heads/$1"
  git show "FETCH_HEAD:$2" > "$FILE.tmp"
  python3 -c 'import json,sys; s=json.load(open(sys.argv[1])); assert isinstance(s,dict)' "$FILE.tmp"
  mv "$FILE.tmp" "$FILE"
  echo 'safe_to_persist=true' >> "$GITHUB_OUTPUT"
  echo "Loaded notifier state from $1"
}
BR="notifier-state-${STATE_KEY}"
if probe "$BR"; then
  load "$BR" "notifier_${STATE_KEY}.json"
elif [ "$STATE_KEY" != "$ID" ]; then
  LEGACY="notifier-state-${ID}"
  if probe "$LEGACY"; then
    load "$LEGACY" "notifier_${ID}.json"
  else
    echo 'safe_to_persist=true' >> "$GITHUB_OUTPUT"
    echo 'Confirmed shard and legacy branches absent; first-run silent seed allowed'
  fi
else
  echo 'safe_to_persist=true' >> "$GITHUB_OUTPUT"
  echo 'Confirmed branch absent; first-run silent seed allowed'
fi
