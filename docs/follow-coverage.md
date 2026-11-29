# Read-only follow coverage and planning

Run from the repository root with Python 3 and `requirements.txt` installed:

```sh
python follow_coverage.py --tracker admin --priority 1984844849
```

This command only sends GET requests. It does not follow users, query presence,
post to Discord, update notifier state, or change scheduled workflows. It uses
the existing tracker configuration, including both Admin groups and source filters.
Disabled trackers can be inspected explicitly without enabling them.

## Credentials and output

Supply existing pool cookies through environment variables: `ROBLOX_COOKIE`,
`ROBLOSECURITY`, or `ROBLOSECURITY_1` through `ROBLOSECURITY_20`. Duplicate cookie
values are inspected once using the existing scanner's pool-discovery helper.
Use your local environment's secure secret-entry mechanism; do not paste cookies
into chat, scripts, shell command history, or committed files. This command does
not retrieve GitHub Actions secret values and does not automatically load `.env`.

The terminal maps each configured secret slot to its authenticated username and
reports whether the follow-list read completed. Response bodies, cookies, and
exception text are not printed. Account identities and follow relationships are
still personal data: do not publish the resulting report without reviewing it.

The default JSON output is `state/follow-coverage.json` (already Git-ignored).
Use `--output` to change it, keeping generated reports outside committed files.

## Reading the report

- `observed_followed_count`: roster members observed in at least one follow list.
- `coverage_complete`: every configured unique account authenticated and all its
  follow-list pages were read successfully. This is not a guarantee against
  changes on Roblox while the report is running.
- `confirmed_unfollowed_count`: set only when coverage is complete; otherwise null.
- `unresolved_count`: members not observed when one or more accounts are unreadable.
- `plan`: all remaining roster members, independent of online/Unknown status.
  Repeat `--priority USER_ID` to order selected roster members first. Priorities
  outside the roster are reported separately, not silently added to the roster.
- `plan_status`: `ready` for complete reads; otherwise `provisional_do_not_execute`.

A potential follow gap does **not** prove that a user is online, has follower-only
privacy, or is currently being missed by the tracker. Public presence can work
without following. This planner does not perform follows, even for a ready plan.
A future local executor must revalidate coverage before making changes.

Exit codes: 0 = complete report, 2 = incomplete coverage (report written),
1 = report could not be generated. A failed run does not overwrite an older
report; check the exit status and `generated_at` before using an existing file.

On throttling, the account read stops and is explicitly marked incomplete instead
of retrying aggressively or treating a partial list as authoritative. Wait before
rerunning; opening additional browser profiles does not multiply IP-level limits.

## Scope

This is the diagnostic/planning phase. No local follow executor is included yet.
The existing automatic Unknown-follow behavior remains unchanged until this
read-only report and the manual visibility test have been validated.
