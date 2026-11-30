# Notifier presence pacing

`join_notifier.py` shares one `PresencePacer` across all accounts and worker
threads in a process. Every presence request attempt, including CSRF and 429
retries, must obtain admission. Requests start at least `60 / 54` seconds apart
(target: 54 starts/minute). Idle time does not accumulate burst credits.

This leaves headroom below the historically observed ~60 requests/minute/IP
ceiling. It is a conservative initial setting, not a promise about Roblox's
current limits. Other processes sharing the egress IP are not coordinated.

A 429 extends a shared monotonic-clock cooldown. Waiting workers recheck it under
a lock before admission; they do not all obtain reserved slots at cooldown expiry.
Long cooldowns exceeding the existing maximum short pause cause calls to return
without sending requests until the remaining cooldown is short enough to wait.
Invalid Retry-After values use a five-second fallback. Existing per-account
cooldowns and retry budgets remain in place.

## Trade-offs

The change affects notifier presence requests only, not standing-embed scans,
follow requests, Discord delivery, roster definitions, or join detection rules.
Large sweeps may take longer. Parallel HTTP sessions and mid-sweep announcement
streaming remain enabled, but request starts are paced across the whole process.

## Validation

Offline tests cover spacing, no idle bursts, shared cooldowns, cooldown extension,
parallel admission, long cooldown refusal, and account-level 429/CSRF retries.
These tests do not establish live latency or completeness.

After deployment, compare several consecutive Admin and Video Star run annotations:

1. Sum `429s` and `presence requests` per tracker; compare their ratio with the
   pre-change sample (Admin 471/2154; Video Stars 196/970 in run 46212981176).
2. Compare average sweep duration and polls completed per run.
3. Confirm known visible follower-only users still resolve and new join webhooks
   succeed. A continuing session should not produce repeated join pings.
4. Do not interpret `polls ok` as proof every user's presence was answered, or a
   lower request count as proof detection improved.

Keep activity differences and Roblox's changing limits in mind. If 429s improve
but detection latency worsens materially, revisit batch usage and redundant
presence passes rather than increasing cookie rotation or blindly raising traffic.
