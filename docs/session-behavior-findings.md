# Session-sequence characterization

`tests/test_notifier_session_sequences.py` exercises current behavior at the
`detect()` boundary. These are offline characterization tests, not fixes, live
incident confirmations, or proof of actual Roblox joins. No production code,
requests, waits, workflow configuration, or alert payloads are changed.

## Behaviors covered

| Input sequence | Current result |
| --- | --- |
| Continuous same-server observations | No repeat alert |
| Short missing-visibility gap | Same-server return is silent |
| Entirely failed polls | Caller skips detect; last-seen is not refreshed |
| Same-server return after more than 180 seconds | Observation-gap alert |
| Same-server return at exactly 180 seconds | Silent (inclusive grace boundary) |
| Real departure vs unresolved absence, as passed to detect | Indistinguishable |
| Changed server, streaming callback then final sweep | Immediate alert, no duplicate final-pass alert after successful delivery |
| Alternating A/B/A/B server answers | Alert for every change |
| Server temporarily hidden while game remains resolved | Known server retained; no repeat on restoration |
| First detection with hidden server | Waits existing 30-second window, then announces once |
| Failed delivery for a changed server, then same server observed | Pending retained, but continuity shortcut prevents immediate retry |

The test harness models successful delivery by clearing pending state, as the
caller does. It models failed polls by not invoking detect. It does not simulate
HTTP retries, workflow restarts, every load-state migration, or the complete poll
merger; those are outside this test module's scope.

## Important limitations reproduced

1. **Absence is ambiguous.** The detector receives target-game records, not an
   explicit distinction between offline, another game, missing data, and hidden
   presence. More than the grace window without a target-game observation can
   generate a same-server reappearance alert. These tests do not prove that any
   particular live notification was false.
2. **A changed server is evidence, not independent verification.** Alternating
   API answers and genuine rapid hopping both generate server-change alerts.
   Per-transition evidence is needed before introducing debounce or confirmation
   rules, which could delay valid switch announcements.
3. **Delivery retry can be suppressed by continuity.** The detector updates
   `last_job` before the webhook is accepted. If a switch delivery fails, the next
   same-server observation can return early while leaving the pending entry in
   state. This is separate from duplicate alerts and should be investigated with
   caller-level mocked webhook tests before changing acknowledgment behavior.

## Recommended follow-up

Prioritize a caller-level reproduction of failed-delivery recovery. A safe fix
should allow retry of an unacknowledged announcement without duplicating accepted
ones, changing normal join latency, or adding Roblox requests. Account for
streaming and final-sweep calls as well as state persisted between workflow runs.

For ambiguous server transitions, consider privacy-conscious correlation evidence
before changing alert decisions. No raw-server-ID diagnostic logging or new
correlation mechanism is introduced in this change. Keep any future fix separate
from pacing, interval, and concurrency changes so performance effects stay clear.

## Caller-level delivery recovery reproduction

`tests/test_notifier_delivery_recovery.py` now exercises `main()` with simulated
poll callbacks and webhook outcomes, real local state saving/loading, and a fake
clock. Metadata and background threads are mocked; accidental HTTP requests fail
the test. These tests do not send messages or query Roblox.

Confirmed at the caller boundary:

- An accepted streamed server-switch announcement is not repeated by the final
  sweep, later polls, or the next invocation loading the saved state.
- When `post_webhook` returns failure for a switch, the pending entry remains but
  matching-server observations do not invoke it again, including after state
  save/load into the next invocation.
- A subsequent different-server observation can replace the failed event and
  produce a successful announcement for the newer server.

The webhook result is mocked **after** the helper's own HTTP retry/fallback logic;
this reproduces failure recovery once that helper has exhausted its attempts,
not failure of each individual HTTP request. It does not prove a production
message was lost. A timeout after Discord accepted a message is inherently
ambiguous and can also make naive retries duplicate messages.

No repair is included yet. A follow-up should explicitly separate observed
session identity from announcement acknowledgment and define retry eligibility,
expiry, superseding events, and restart behavior. Simply bypassing continuity
checks whenever pending exists is insufficient: existing age-pruning, streaming
callbacks, and uncertain delivery outcomes need review to avoid duplicate alerts
or indefinite retries. Keep successful first-attempt delivery latency unchanged.

## Narrow recovery implementation (pending review)

A limited repair now covers **explicit HTTP 429 rejection only**. The webhook
helper returns optional internal delivery evidence without changing its existing
two-value public result. Deferred retries are permitted only if its failed helper
call saw rate-limit responses with no transport errors or server errors that
could make acceptance uncertain. Its pre-existing immediate HTTP retry behavior
is otherwise unchanged; this is not a general exactly-once delivery guarantee.

For a rate-limited event with a known server, the caller persists a small
`delivery_retries` map alongside pending state. It retries only when that exact
session remains observable, after at least 30 seconds or the reported cooldown,
whichever is longer. There are at most three deferred sends, and the event expires
after the existing ten-minute pending lifetime. A newer observed server/game
supersedes the old event. Successful acceptance clears pending/retry state. An
ambiguous or permanent failure during recovery terminates the deferred event.
Target changes and stale-state reseeding discard retry metadata.

No new Roblox requests, sleeps, interval changes, grace changes, or Discord text
changes are introduced. The ordinary successful first-attempt path remains
immediate. Recovery does add bounded Discord sends and can consume time when the
existing webhook helper itself retries/waits on failure; zero latency impact
during a Discord outage is not promised. No extra waits are inserted into the
polling loop to reach the next retry time.

Unclassified/ambiguous failures retain the previous handling, including its
limitations. Pending entries from before deployment have no reliable rejection
evidence and are not automatically opted into recovery. Known-session recovery
is intentionally narrower than retrying every failed announcement.

Tests now cover caller-level cooldown, actual state handoff, superseding events,
attempt limits, expired/unobservable sessions, successful acknowledgments, and
transport evidence distinguishing clean 429s from timeouts/server errors. These
are mocked tests; production notification loss or recovery has not been verified.
