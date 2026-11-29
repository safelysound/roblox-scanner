#!/usr/bin/env python3
"""Read-only pool identity, follow coverage, and priority planning. Never POSTs."""
import argparse
import json
import sys
import time
from pathlib import Path

import requests

from developer_scanner import _get_all_cookies, load_user_ids
from tracker_scanner import (
    fetch_group_members, filter_group_source_members, load_tracker_config,
)


def inspect_account(slot, cookie, session=None):
    """Return only safe identity/follow data; never serialize headers or response bodies."""
    result = {"slot": slot, "authenticated": False, "complete": False,
              "following": [], "error": None}
    session = session or requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    session.cookies.set(".ROBLOSECURITY", cookie, domain=".roblox.com")
    following = set()
    try:
        response = session.get("https://users.roblox.com/v1/users/authenticated", timeout=15)
        if response.status_code != 200:
            result["error"] = f"identity_http_{response.status_code}"
            return result
        identity = response.json()
        uid = int(identity["id"])
        result.update(authenticated=True, userId=uid, username=identity["name"])
        cursor = None
        seen = set()
        while True:
            params = {"limit": 100, "sortOrder": "Asc"}
            if cursor:
                params["cursor"] = cursor
            response = session.get(
                f"https://friends.roblox.com/v1/users/{uid}/followings",
                params=params, timeout=15,
            )
            # Stop rather than hammering or interpreting a partial list as complete.
            if response.status_code != 200:
                result["error"] = f"followings_http_{response.status_code}"
                break
            page = response.json()
            entries = page["data"]
            if not isinstance(entries, list):
                raise ValueError("invalid data")
            following.update(int(entry["id"]) for entry in entries)
            cursor = page["nextPageCursor"]
            if cursor is None or cursor == "":
                result["complete"] = True
                break
            if not isinstance(cursor, str) or cursor in seen or not entries:
                result["error"] = "invalid_pagination"
                break
            seen.add(cursor)
            time.sleep(0.3)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        result["error"] = "request_or_schema_error"
    finally:
        result["following"] = sorted(following)
        session.close()
    return result


def load_roster(config):
    """Resolve the same union and group filters as the tracker, without presence reads."""
    roster = {}
    sources = list(config.get("groupSources") or [])
    if config.get("groupId"):
        sources.insert(0, {"groupId": config["groupId"]})
    for source in sources:
        members = fetch_group_members(int(source["groupId"]), strict=True)
        for member in filter_group_source_members(members, source):
            roster[int(member["userId"])] = member.get("username")
    for key in ("idsFile", "extraIdsFile"):
        if config.get(key):
            for uid in load_user_ids(config[key]):
                roster.setdefault(int(uid), None)
    for uid in config.get("extraIds") or []:
        roster.setdefault(int(uid), None)
    return roster


def build_report(roster, accounts, priorities=()):
    observed = set()
    for account in accounts:
        observed.update(account["following"])
    complete = bool(accounts) and all(
        a["authenticated"] and a["complete"] for a in accounts
    )
    covered = set(roster) & observed
    remaining = set(roster) - observed
    priority_order = list(dict.fromkeys(int(uid) for uid in priorities))
    ordered = [uid for uid in priority_order if uid in remaining]
    ordered += sorted(remaining - set(ordered))
    return {
        "generated_at": int(time.time()),
        "read_only": True,
        "coverage_complete": complete,
        "roster_count": len(roster),
        "observed_followed_count": len(covered),
        "confirmed_unfollowed_count": len(remaining) if complete else None,
        "unresolved_count": 0 if complete else len(remaining),
        "accounts": accounts,
        "plan_status": "ready" if complete else "provisional_do_not_execute",
        "plan": [{"userId": uid, "username": roster[uid],
                  "priority": uid in priority_order,
                  "reason": "not_followed" if complete else "follow_coverage_unresolved"}
                 for uid in ordered],
        "priorities_outside_roster": [uid for uid in priority_order if uid not in roster],
        "note": "Follow gaps are not evidence of hidden presence or current gameplay.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tracker", default="admin")
    parser.add_argument("--priority", type=int, action="append", default=[], metavar="USER_ID")
    parser.add_argument("--output", default="state/follow-coverage.json")
    args = parser.parse_args()
    try:
        config = load_tracker_config(args.tracker)
        if not config:
            raise ValueError("unknown tracker")
        roster = load_roster(config)
        accounts = [inspect_account(slot, cookie) for slot, cookie in _get_all_cookies()]
        report = build_report(roster, accounts, args.priority)
        report["tracker"] = args.tracker
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except Exception:
        # Do not print exception text: HTTP exceptions may contain sensitive request details.
        print("Coverage report failed; no usable report generated.", file=sys.stderr)
        return 1
    for account in accounts:
        print(f"{account['slot']}: {account.get('username', 'unverified')} | "
              f"authenticated={account['authenticated']} complete={account['complete']} "
              f"observed_follows={len(account['following'])} error={account['error']}")
    print(f"Roster={len(roster)} observed_followed={report['observed_followed_count']} "
          f"confirmed_unfollowed={report['confirmed_unfollowed_count']} "
          f"unresolved={report['unresolved_count']}; plan={report['plan_status']}")
    print(f"Report: {output}")
    return 0 if report["coverage_complete"] else 2


if __name__ == "__main__":
    sys.exit(main())
