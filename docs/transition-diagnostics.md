# Server-transition diagnostics

Normal `announcement_result` logs now include evidence captured when the pending
announcement's diagnostic reason is recorded:

- `fingerprintScope`: random process-local correlation scope;
- `previousServerFingerprint`, `currentServerFingerprint`: 24-character hex tokens
  derived with HMAC-SHA256 and a random 32-byte process-local key, or null when the
  server is unknown;
- `previousObservedAt`, `observedAt`: previous and current observation Unix times.

These supplement the existing reason, gap, server visibility, user ID, notifier
label, pending age, and delivery acceptance fields. They are internal log fields,
not Discord message additions or new Checks annotation contents.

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
