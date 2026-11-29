# Presence batch packing

The notifier first groups pinned users by their designated follower/viewer account.
Previously, spare capacity in those requests was left empty while unpinned users
were sent in separate public requests. The planner now fills spare routed slots
with unpinned users before creating additional public-only batches.

Pinned users never change their designated primary account. Existing account
failover, hidden-presence probes, small-roster appearing-offline checks, server-ID
handling, request pacing, and streaming announcements remain unchanged. Residual
public-only batches still use the rotating sweeper ring. The order of routed
batches receiving public users rotates per poll, so one account does not always
receive the same public checks. Public users may now be checked by follower-capable
accounts rather than exclusively by preferred sweepers; account request distribution
therefore changes. Unknown viewer-specific visibility still depends on discovery
and subsequent pinning, as before.

## Expected effect and limits

This reduces initial-pass request counts when routed batches have spare slots and
unpinned users exist. It cannot improve fully packed batches or eliminate the
required probes of hidden users. A deterministic test shows two partially filled
routed batches plus one public batch becoming two batches with all users retained.
No lower live-latency target is promised. Live sweep and 429 measurements are needed
after deployment; offline request savings alone do not establish latency improvement.

## Baseline before packing

Three main-branch runs inspected before this change:

| Run | Admin 429s / requests | Video Star 429s / requests |
| --- | --- | --- |
| 46216864063 | 79 / 1239 | 41 / 620 |
| 46217231872 | 82 / 1236 | 41 / 632 |
| 46217603677 | 77 / 1245 | 38 / 636 |

Per-shard average sweep times ranged from 17.5 to 22.2 seconds for Admin and
10.9 to 15.3 seconds for Video Stars. These are observations with proactive
pacing but without packing, not matched workload benchmarks.

After deployment compare request counts, average sweeps, 429 ratios, and known
visible follower-only detections across multiple runs. Keep roster and activity
changes in mind. The coverage report and Discord delivery behavior are not changed.
