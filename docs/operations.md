# Operating the trackers safely

## Scope of the maintenance work

The Offline tests workflow runs separately on pull requests or manual dispatch.
It has no Roblox cookies or Discord webhook secrets configured, never dispatches
the production workflow, and uses its own concurrency group. It does not change
polling, pacing, sharding, notification rules, or production job dependencies.
Tests use mocks and a local HTTP server rather than live Roblox/Discord calls.

GitHub-hosted jobs can still share repository/account runner capacity. This suite
is one short job with a five-minute timeout and cancels superseded test runs;
it does not introduce a production wait condition or promise zero queue impact.

The status check is `Python unit tests` in `Offline tests`. A maintainer can make
it required in branch protection after confirming it runs successfully. Adding
the workflow alone does not make passing tests a merge requirement.

Run locally from the repository root:

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## Source of truth for an event

Read `config/trackers.yaml` rather than relying on old event names in comments or
documentation. Check:

- `settings.targetPlaceId`, `targetUniverseId`, and `targetGameName`;
- `settings.paused`;
- each tracker's `enabled`, `anyGame`, sources, and temporary ID files;
- each notifier's shard count and interval.

At the start of this maintenance pass the configured target is Giftsplosion,
with Admin, Video Star, and Developer trackers enabled. This guide does not pause
that event or change any of its settings.

## End an event

For an immediate hard stop, disable **Trackers (Admin / Video Stars / Developers)**
in Actions and cancel its queued and running runs. Disabling a workflow does not
by itself stop jobs already executing. Keep Discord messages unless their removal
is requested separately.

Record the intended between-event state in a reviewed configuration change:
`settings.paused: true`. This is a **soft pause**, not a hard stop:

- automatic dispatches with tracker unset or `all` omit ordinary event trackers;
- `anyGame: true` trackers can still run automatically;
- explicit single-tracker manual dispatches bypass the pause;
- separately scheduled or manually dispatched maintenance workflows have their
  own lifecycle and must be reviewed independently.

Do not enable/disable production just to validate maintenance changes.

## Start a new event

1. Confirm the event's place/universe IDs and permitted participant rosters.
2. Update target name, enabled trackers, and temporary roster files deliberately.
   Preserve permanent/manual IDs unless removal is explicitly requested.
3. Check pause and anyGame settings; review whether developer-ID sync should run.
4. Run offline tests and inspect dry-run output with test data before deployment.
5. Merge the approved configuration and explicitly re-enable the workflow if it
   was disabled. Re-enabling with `paused: false` can resume activity immediately.
6. Inspect completed production runs: roster completeness, state-load continuity,
   sweep duration, presence request/429 counts, and webhook delivery results.

Do not use notifier test mode casually: it sends a sample Discord message.

## Interpreting health and notifications

A green run is necessary but not sufficient proof of complete tracking:

- `polls ok` does not mean every user received a complete presence answer.
- HTTP 429 counts measure requests, not the number of missed players.
- A successful announcement means Discord accepted delivery, not independently
  verified evidence that the person genuinely just joined.
- Missing or hidden presence does not prove a player left the game.
- In the current session logic, a gap longer than the grace window can be treated
  as a rejoin even when the server ID is unchanged. Investigate repeated pings
  before describing them all as genuine arrivals.
- Unknown players remain available in scan data for discovery but are excluded
  from the standing event embeds.
- Detected Joining is a scanner observation time, not a Roblox-provided join time.

For suspicious repeated pings, record user ID, message time, whether the server
changed, state age/reseed information, and nearby request failures. Do not change
pacing, grace periods, or routing based only on the total announcement count.

## Next maintenance phases

Before altering session decisions, add offline reproductions for confirmed
server switches, same-server rejoins, missing/failed observations, and transient
visibility loss. Add per-announcement reason diagnostics without extra Roblox
requests, then compare with actual examples before changing behavior. Keep that
work separate from polling-performance changes and verify both latency and
correctness before any production rollout.

## Announcement reason diagnostics

Each attempted normal announcement logs one `announcement_result` JSON record
with user ID, notifier/shard, delivery acceptance, dry-run flag, pending age,
and the reason recorded when the pending decision was observed. No raw server
IDs, cookies, tokens, or webhook URLs are added by this diagnostic.

Reasons:

- `first_observation`: no previous target-game observation in retained state;
  not proof of the exact moment the user joined.
- `server_changed`: current and previously recorded server IDs differ.
- `game_changed`: the recorded game identity changed (relevant to anyGame mode).
- `observation_gap`: the last observation exceeded the grace window. This is
  **not proof of a departure/rejoin**; visibility loss can produce the same signal.
  `sameKnownServer` helps identify same-server reappearances.
- `pending_from_previous_observation`: pending state exists but this process
  did not retain its originating evidence. Do not invent a more specific reason.
- `unknown`: diagnostic evidence unavailable.

The existing end-of-run notice includes reason counts for accepted deliveries
(or simulated deliveries when explicitly marked `dry_run=True`), so coarse audits
can use Checks annotations even when detailed log downloads are unavailable.
Failed deliveries are logged but do not increment successful reason counts.
Diagnostic details are transient; they do not change the persisted state schema,
Discord payload, retry rules, grace window, or announcement eligibility.

## Validated case: DevoidOfDebt / NeoNova56918

This is a single end-to-end case, not a guarantee of detection or delivery for
all historical arrivals.

- The user observed DevoidOfDebt (`1984844849`) playing Giftsplosion with a Join
  button while signed into following account NeoNova56918 (`10371342254`). They
  confirmed the browser observation remained the same after the manual query.
- [Manual diagnostic run 50425757197](https://github.com/safelysound/roblox-scanner/actions/runs/50425757197)
  authenticated that viewer in existing slot `ROBLOSECURITY_10`. The user supplied
  its safe JSON result because Actions log downloads were inaccessible from the
  audit environment. It returned presence type 2, place/root place
  `132335197074703`, universe `10787667405`, and serverVisible=true, without an
  error. Browser and API therefore agreed in this comparison; do not label this
  target hidden from that viewer.
- A read-only production-state inspection found the target on the Admin roster,
  routed to `ROBLOSECURITY_10` in `admin-5`, with a known server and matching game.
  Its last observation was about 30 seconds before the manual query. No pending
  announcement or deferred retry existed at inspection time. Those facts alone
  would not prove delivery.
- [Run 50408642365](https://github.com/safelysound/roblox-scanner/actions/runs/50408642365)
  recorded an actual accepted announcement for that user at 2026-12-18 23:19:06 UTC
  (5:19:06 PM America/Chicago). Reason: server_changed; pending age zero;
  dryRun=false. The prior target-game observation was about 25 minutes earlier.
  This is a new observed server, not proof of the exact Roblox join time.
- The user supplied Discord screenshots showing the alert at 5:19 PM on December
  18, with a join link matching the server in the inspected production state.
  This independently confirms that this alert appeared in Discord.

The history audit inspected 95 shard jobs spanning roughly eight hours. Only 41
had newer per-user evidence notices; those notices omitted no records and showed
one attempt for this target. Absence of other attempts is not proof that no prior
alerts were sent, especially before evidence notices existed or in interrupted
runs. No polling, privacy workaround, account additions, or alert-rule changes
were justified by this case. No credentials, screenshots, or raw server IDs are
included in this documentation.

### Intake for a suspected missed alert

Collect target user ID, approximate time/timezone, expected game, browser viewer
username, visible game/Join status, and whether an alert is absent or merely late.
Never request cookies or session exports. Check roster, shard health/state,
viewer routing, per-user attempt evidence and delivery result separately. Use the
manual visibility diagnostic only when needed, with a near-simultaneous browser
observation; it consumes shared API/runner capacity. See `visibility-probe.md`.
