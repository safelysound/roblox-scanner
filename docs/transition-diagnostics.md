# Server-transition diagnostics

Normal `announcement_result` logs now include evidence captured when the pending
announcement's diagnostic reason is recorded:

- `fingerprintScope`: random process-local correlation scope;
- `previousServerFingerprint`, `currentServerFingerprint`: 24-character hex tokens
  derived with HMAC-SHA256 and a random 32-byte process-local key, or null when the
  server is unknown;
- `previousObservedAt`, `observedAt`: previous and current observation Unix times.

These supplement the existing reason, gap, server visibility, user ID, notifier
label, pending age, and delivery acceptance fields. Full records remain in internal
logs. A bounded allowlisted sample is also emitted in a Checks notice at normal
run completion, as described below. Discord messages remain unchanged.

## How to interpret

Compare tokens **only when fingerprintScope matches**. For the same user, a record
A -> B followed by B -> A identifies a reversal in the observed answers. It does
not establish whether Roblox returned inconsistent data or the player really
switched back. Do not change debounce or alert eligibility on this evidence alone.

The key is never serialized or logged. Each notifier process gets a fresh key and
scope; unrelated runs deliberately produce different tokens for the same server.
This prevents persistent cross-run correlation without requiring a new secret or
state migration. Consequently this change cannot diagnose alternating answers
across workflow boundaries. If persistent correlation becomes necessary, review
its key management and retention separately rather than assuming these tokens
are globally stable.

A 96-bit truncated token has a very small nonzero collision probability. Tokens
are diagnostic hints, not security identifiers or replacements for real IDs in
session comparisons. Existing functional state still contains actual server IDs
as required for session tracking; this change does not claim to remove those.

Evidence describes the **originating pending decision**, not necessarily the
later delivery attempt. A delayed server resolution can leave an origin token
null, and deferred retries in the same process retain their original evidence.
After restart, a pending/retry event may lack transient diagnostic evidence and
be logged with reason `unknown`; do not infer a transition that was not captured.
Use existing delivery logs and pending age to distinguish attempts from arrivals.

## Behavior and overhead

Alert decisions, saved session format, polling, pacing, and Discord payloads are
unchanged. There are no added HTTP requests, sleeps, jobs, or state writes. Keys
are generated once on module import; fingerprints are computed only when a
pending diagnostic record is created/refreshed, not on continuing-session fast
paths. Local hashing/log size has a small cost; no live latency improvement or
zero-cost guarantee is claimed.

Tests cover keyed stability, independent-process scopes, A/B/A/B correlation,
unknown IDs, preserved pending evidence, state/decision equivalence, and skipping
hash work when diagnostics are disabled or a session continues normally.

## Bounded Checks evidence

At normal polling-loop completion, `join_notifier.py` emits one notice titled
`announcement evidence <notifier/shard>`. The JSON message contains `totalAttempts`,
`included`, `omitted`, and an ordered `records` array. Fetch it with the job's Checks
annotations endpoint when full log downloads are inaccessible. GitHub may limit
or truncate annotations; offline formatting tests do not guarantee live rendering.

The sample retains the first 20 attempts within a 12,000-byte record budget.
Once the budget is exceeded, later attempts are counted but not retained, so this
is an ordered prefix, not a complete audit trail. Numeric fields are finite and
bounded, tokens must match their expected hex lengths, reasons are enumerated,
and booleans must actually be booleans. Unknown keys, raw server IDs, cookies,
webhook URLs, and arbitrary response/exception text are not copied. Workflow-command
escaping is applied, including the bounded annotation title.

Both accepted and failed sends are included. `deliveryAccepted` describes the
helper's result; `dryRun` identifies simulated sends. An attempt is not necessarily
a distinct player arrival. An empty sample means no announcements were attempted
in that process, not that no players joined. Runs interrupted by cancellation,
crashes, or timeouts may never emit the final notice; detailed logs are still the
fallback for partial runs. The existing health/reason summary is unchanged.

These fields are **not anonymous**: user IDs, activity timestamps, and within-run
server relationships can be visible to anyone who can read this repository's
Actions annotations. No new raw server identifiers or secrets are published.
Do not interpret fingerprints as proof of actual travel or compare different
scopes. No process-local fingerprint keys are exposed or persisted.

Collection performs bounded local validation/serialization per attempted
announcement. Notice emission happens after polling and the existing health
summary. There are no new HTTP calls, jobs, state writes, delays, or changes to
notification decisions; a small amount of local CPU/memory/output work is added.
