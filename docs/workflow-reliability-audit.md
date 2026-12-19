# Read-only workflow reliability audit

## Scope

Inspected GitHub Actions job/step metadata and Checks annotations for 12 completed
main dispatches, run 50401242404 through 50409348604 (creation times 22:25–23:20 UTC
on 2026-12-18). All use main commit 88fc3ab. No new runs were dispatched and no
production code, configuration, state, or settings were changed. Raw log downloads
remain unavailable here. Metrics describe this sample, not a controlled benchmark.

## Findings

- Four runs succeeded, seven were cancelled, one failed. Overall run conclusions
  do not imply every notifier failed: 127 notifier job step sets were inspected.
- Successful Watch steps generally took 275–321 seconds. No evidence here that
  the diagnostic summary extended polling into a multi-minute slowdown.
- Normally short Git steps sometimes took about five minutes: notifier checkout
  315 seconds, follow-route load 300, notifier-state load 303 (two jobs), and
  notifier-state persistence 304. Checks include explicit Git connection-timeout
  messages at approximately 300,000 milliseconds.
- Five notifier jobs exceeded their eight-minute job limit; one merge exceeded
  its ten-minute limit. The long Git steps can consume the budget before or after
  a normal Watch interval. Raising the job timeout would allow these stalls to
  occupy serialized slots longer, not repair their cause.
- The failed run, 50407929765, had Git exit 128 at tracker timestamp load/persist.
  Its annotations do not establish a state-write conflict. Do not label it one
  without a non-fast-forward/rejected-write error or equivalent evidence.
- Concurrency uses cancel-in-progress:false. An annotation cancelling a pending
  job because a higher-priority waiting request exists does not establish that
  an active Watch was interrupted. GitHub may replace pending jobs independently.
- Across adjacent successful Watch intervals for each shard: 112 pairs, median
  end-to-next-start spacing 14 seconds, range 10–563 seconds; six exceed 60 seconds.
  Because interrupted Watches are excluded, the large spacings are NOT proven
  observation outages of that length. They show irregular successful handoff
  coverage requiring inspection of intervening partial jobs.
- No fresh-start/reseed annotations were found in this window. This does not
  invalidate earlier confirmed connectivity-triggered reseeds in another window.
- Follow jobs also report challenge/rate-window exhaustion. Those are separate
  from notifier Git stalls; do not respond by adding CAPTCHA services or retries.

Example: https://github.com/safelysound/roblox-scanner/actions/runs/50405737363
had a notifier-state load lasting 303 seconds. Another example,
https://github.com/safelysound/roblox-scanner/actions/runs/50401242404,
had a follow-route load lasting 300 seconds.

## State-loader review

The workflow distinguishes an absent shard branch (ls-remote exit 2) from remote
errors during its initial probe, but the unknown/error branch still continues
with no state. Legacy probing also combines absence and connectivity failure in
one conditional. Later persistence can publish the freshly created baseline,
replacing previous continuity/retry information. Successful presence polls cannot
reconstruct all missing delivery history. Fetch/show errors after a successful
probe instead fail the step. These are materially different paths.

## Recommended next implementation (not applied)

1. Bound Git network operations in runtime load/persist steps, with a small total
   budget rather than multiplying long timeouts across existing retries. Cover
   both slow transfer and connection establishment; low-speed settings alone do
   not reliably cap every hang. Keep successful paths free of additional sleeps
   or requests. Checkout needs its own compatible treatment, not an assumption
   that a later shell timeout covers it.
2. Make state loading return distinct loaded, genuinely absent, and unavailable
   results, including legacy lookup. On unavailable state, do not silently publish
   a replacement baseline. Choose explicitly between skipping that shard's Watch
   for the invocation or a carefully designed read-only fallback. Either has an
   availability tradeoff and needs approval; neither is a zero-risk fix.
3. Gate persistence on successful authoritative loading or confirmed absence,
   not merely file existence. Test failures at probe, fetch, show and push, plus
   genuinely new branches and legacy migration. Use mocked Git offline.
4. Do not alter polling, pacing, shard count, grace, concurrency or job timeouts
   without separate evidence. No confirmed write race justifies locking changes.

Local audit scratch output was deliberately kept outside the repository; no raw
user activity dataset or full workflow responses are committed.

## Implemented on the maintenance branch

- Tracker-workflow Git fetch/push/ls-remote calls now have a 10-second command
  limit plus a two-second kill grace. Existing write retry counts remain intact;
  the notifier push loop has a worst-case network/retry budget of roughly 68
  seconds rather than four potentially five-minute attempts. Exhausted pushes
  explicitly fail the persistence step (which remains continue-on-error).
- Checkout has a one-minute step limit, including the action's own retries.
  This can fail checkout during a transient outage rather than eventually
  succeeding; no Watch can run without source checkout in either case.
- The notifier state loader has a 45-second overall budget. It checks current
  and, where applicable, legacy branches separately. Only ls-remote exit 2 is
  absence. Probe errors/timeouts, fetch/show errors and invalid/non-object JSON
  fail loading, so normal step dependency skips Watch. Persistence additionally
  requires the loader's safe_to_persist output. Output is emitted only after
  confirmed absence or successful atomic installation of parsed JSON.
- A confirmed absent branch still permits normal first-run silent seeding.
  Existing stale-state and valid-object state normalization rules are unchanged.
- Optional follow-route reads remain best effort but now warn that failure is
  not necessarily branch absence. Route merge semantics are otherwise unchanged.
- Successful paths gain no additional sleeps or network calls. Polling, shard
  counts, grace, concurrency, notification rules and job timeouts are unchanged.

Offline tests exercise the actual shell loader with mocked Git, including current
and legacy absence, legacy migration, probe errors/timeouts, fetch/show failures,
invalid JSON, and atomic-output/persistence authorization. Workflow assertions
cover timeout wiring and the persistence gate. All 105 tests pass locally. Actual
GNU timeout execution bounds command runtime; tests simulate its timeout exit code
without introducing long sleeps. Live recovery under a real GitHub outage remains
unverified. No workflow was dispatched for testing and no intentional alerts sent.

## Follow-up: bounded read retry (maintenance branch)

Recent failure emails included checkout timeouts, unavailable notifier state, and
tracker timestamp read/write timeouts. A workflow failure can originate outside
the live notifier matrix; do not equate it with all tracking being down.

Standalone Git reads now use `scripts/retry_git_read.sh`: up to two attempts of
four seconds each with a half-second kill grace, no backoff sleep. The total
network execution allowance is at most nine seconds (plus local process/file
handling), compared with the prior ten seconds plus two-second kill grace. The
45-second state-loader outer limit is unchanged. Successful reads use one request;
recovery consumes one additional request only after a qualifying failure. A
shorter per-attempt deadline may reject a slow healthy read: live improvement is
not guaranteed and needs comparison after deployment.

Only fetch and ls-remote (optionally with -C) are accepted. Exit 2 returns immediately
so confirmed absence remains distinct. Timeout/kill/Git fatal exits 124/137/128
permit one retry; other errors return immediately. Git exit 128 includes permanent
errors as well as transport failures, so this is a bounded best-effort retry, not
reliable transport-error classification. Failed-attempt stdout is discarded to
avoid mixing partial reference data into successful output; stderr is preserved.

Applied to current/legacy notifier state probes/fetches, optional notifier route
loading, tracker timestamp loading, timestamp persistence's read-before-write,
and the best-effort message-ID refresh. Reads already inside write retry loops
are unchanged to avoid retry multiplication. Push behavior is unchanged, including
explicit timestamp-push failures. Checkout retains its one-minute limit and the
action's existing internal retry behavior; another checkout retry is not added.
Therefore this change will not eliminate all failure emails. Notification settings,
job failure visibility, production polling and alert decisions remain unchanged.

Offline validation: all 124 tests pass, including retry exhaustion, immediate
absence, fatal/timeout recovery, argument preservation, failed-output isolation,
write-command rejection, and actual state-loader recovery before persistence is
authorized. Existing tests still confirm permanent load failures cannot authorize
saving. No live test runs were dispatched or settings changed in this follow-up.
