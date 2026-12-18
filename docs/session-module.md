# Notifier session module

`notifier_sessions.py` owns the existing session functions:

- `is_hunt`: resolved target-game membership predicate;
- `fresh_state`, `load_state`, `save_state`: persisted session state, migrations,
  shard filtering, reseeding, and atomic writes;
- `detect`: join/switch decisions, pending entries, and deferred-delivery retry
  eligibility/expiry based on observations and caller-provided time.

`PENDING_MAX_AGE`, `STATE_MAX_STALE`, and the mutable `LOAD_INFO` dictionary live
there too. `join_notifier.py` re-exports these objects directly, without function
wrappers, preserving existing function imports and signatures. When instrumenting
session internals, patch the defining module (`notifier_sessions`) rather than
assuming reassignment of a re-exported constant changes its defining globals.

Polling, account routing, pacing, metadata fetching, webhook transport, delivery
acknowledgment, and scheduling remain in `join_notifier.py`. The session module
imports only Python's standard library and performs no network operations or
background work on import. State-loading log text and stderr behavior are retained
with a local logger; there is no dependency back to the notifier entry point.

This extraction changes no decision rules or persisted JSON schema. As a review
check, all five moved function ASTs were compared against the pre-extraction
commit and were identical. Existing session-sequence and caller-level webhook
recovery tests continue to exercise the re-exported functions. Additional tests
cover direct standalone state round trips, API identity, and transport-free import.

There are no additional per-poll dispatch wrappers, sleeps, HTTP calls, or jobs.
A single small local module import is added at process startup. No measured live
performance claim is made until deployed. Known ambiguities documented in
`session-behavior-findings.md` remain; extracting logic is not a fix for them.
