# One-shot same-viewer visibility comparison

`visibility_probe.py` is an opt-in local diagnostic, not a production poller or
follow executor. It uses an explicitly named existing credential slot, authenticates
that viewer once, then makes one presence query for at most five targets. The
presence endpoint uses POST as a read query; it does not mutate Roblox accounts.
No retries, pagination, follow-list reads, Discord calls or state writes occur.
A response error stops the probe; it does not rotate to another viewer.

## Prerequisites

Install requirements.txt. Configure a pool credential through your environment's
secure secret entry mechanism, never chat, a committed file, or shell history.
The tool cannot read GitHub Actions secret values. Do not copy credentials out of
a browser to share them with someone else. Without authorized credentials and a
browser session for the same account, the comparison cannot be completed.

Example (slot name only, not a cookie value):

```sh
python visibility_probe.py --slot ROBLOSECURITY_1 --user 1984844849
```

Repeat --user for up to five IDs. The JSON prints the authenticated viewer ID and
username, selected slot, query start time, each returned presence type, visible
place/universe IDs and a boolean for server-ID visibility. Raw server IDs,
location text, cookies, response bodies and exception text are not exported.
It does not print a join URL. No report file is written; if retaining output,
use a private location or ignored state/ directory. Account identities and activity
are personal data even without raw server IDs.

Exit 0 means a complete structurally valid response, not confirmed target-game
presence. Exit 2 means incomplete/failed observations; exit 1 covers a missing
credential. Argument errors also use argparse's exit 2. Missing users are explicitly
marked missing, never converted to offline. A 429 or failed identity is not privacy
evidence. Avoid rapid repeats; this manual probe still consumes API capacity.

## Browser comparison

1. Read the returned viewer username/ID. Use an authorized browser session signed
   into exactly that account, not your personal account or an anonymous window.
   The tool reports identity so slot names need not have been labelled beforehand.
2. Open the target profile around the same time. Record the browser observation
   time, whether it shows offline/online/in-game, game name and whether a Join
   button appears. Do not click Join or change follow relationships for this test.
3. Compare the browser game with returned place/universe IDs and the configured
   target, not merely presenceType=2. Types: 0 offline as reported to this viewer,
   1 online, 2 in-game, 3 Studio. These are observations, not proof of true activity.
4. Share only viewer username, target ID, times, safe output fields and browser
   observations—not cookies, headers, session exports, or unredacted screenshots.

A difference can reflect observation timing, browser caching, viewer-specific
privacy, or differences between Roblox endpoints. Neither an absent server ID nor
an offline response proves a player is hidden globally. Following is not always
required, and a visible Join button does not prove presence in the event game.
This tool does not inspect follow status or resolve that distinction by itself.

The initial candidate is DevoidOfDebt (1984844849), for whom follower visibility was
previously observed by the user. Only run a meaningful comparison while the user
can independently observe relevant activity; do not infer failure from an idle
account. Offline mocked tests validate safe behavior but cannot validate live
browser/API agreement. This tool is intentionally not wired into scheduled jobs.

## Manual GitHub workflow (no local credentials needed)

The `Manual same-viewer visibility probe` workflow is dispatch-only: no schedule,
PR, or push trigger. It uses existing Actions secrets with read-only repository
permissions and does not persist Git credentials. It must first exist on the
default branch before GitHub accepts dispatches. It does not add/update secrets.

Inputs default to viewer `NeoNova56918` and target `1984844849` (DevoidOfDebt).
Inputs go through quoted environment variables, not interpolation into shell code.
The command validates the username and target before making requests.

Username mode (`--viewer NeoNova56918`) authenticates distinct configured cookies
one at a time until it finds that exact username, ignoring case. It does not query
presence as other viewers or print their identities. Duplicate credentials are
queried once. This discovery adds up to 22 identity GETs, with a ten-second timeout
per request; 429 stops discovery entirely. Other unreadable accounts are skipped,
so failure to find the viewer is reported as not-found-or-unreadable, not proof
the account is absent. There are no retries. Discovery stops at the first match.
The matching account's identity is then rechecked by the normal probe before its
single presence POST. A mismatch stops without querying target presence.

The workflow has an eight-minute overall timeout, separate from production jobs.
It may still share runner and IP capacity: do not dispatch it repeatedly or claim
it is entirely without resource impact. It stores no artifacts and prints only
the diagnostic JSON to the run log (with GitHub's usual retention/access rules).
Public repository readers may see the selected viewer, target activity and slot
name; no credential values are intentionally printed.

After merging, dispatch once when the user is ready to observe the target. Ask
them to refresh the same target profile as the query runs and record time, game,
and Join-button availability. Queue delays mean an earlier browser observation
is not a simultaneous comparison. This workflow does not prove browser/API
agreement until both observations have actually been collected.
