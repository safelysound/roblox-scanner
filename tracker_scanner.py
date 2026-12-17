#!/usr/bin/env python3
"""
Universal Tracker Scanner — single scanner for all trackers (Admin, Video Stars, Developers).
Reads config/trackers.yaml (id, groupId, idsFile, extraIds), supports sharding and a multi-cookie pool.
Presence/cookie helpers live in developer_scanner.py.

Usage:
  python tracker_scanner.py --tracker admin --shard 0 --shards 3 --json shard_0.json --verbose
  python tracker_scanner.py --tracker developers --place-id 74205509034203 --json out.json
  python tracker_scanner.py --group-id 1200769 --place-id 74205509034203 --json out.json
  python tracker_scanner.py --user-ids-file config/developer_ids.txt --json out.json
"""
import argparse, json, csv, time, sys
from pathlib import Path

import requests
import yaml

# Helpers shared with developer_scanner. Imported directly on purpose: if this import
# breaks we want the run to fail loudly, not silently produce empty presence data.
from developer_scanner import (
    DEFAULT_GAME_NAME,
    _get_all_cookies,
    _log_cookie_status,
    _get_my_id,
    _seeded_session,
    _profile_shows_hunt,
    _get_followings,
    _cookie_headers,
    _set_pool_followings_hint,
    fetch_user_info,
    fetch_user_infos,
    fetch_presences,
    load_user_ids,
    resolve_universe_id,
    resolve_game_name,
)

DEFAULT_PLACE_ID = 116463962153167
DEFAULT_UNIVERSE_ID = 10770728771
GROUP_API = "https://groups.roblox.com/v1/groups/{group_id}/users"
GROUP_PAGE_LIMIT = 100

def _request_with_backoff(session, method, url, max_retries=6, **kwargs):
    import random
    for attempt in range(1, max_retries+1):
        try:
            resp = session.request(method, url, timeout=15, **kwargs)
            if resp.status_code == 429:
                retry = resp.headers.get("Retry-After")
                try:
                    ra = float(retry) if retry else 0.0
                except ValueError:
                    ra = 0.0
                # groups.roblox.com sliding windows need ~12s per attempt (Retry-After often reports 5s early)
                wait = max(ra, 12.0)
                time.sleep(wait + random.uniform(0, 1))
                continue
            if resp.status_code >= 500 and attempt < max_retries:
                time.sleep(2 * attempt)
                continue
            return resp
        except Exception:
            if attempt == max_retries:
                return None
            time.sleep(1+attempt)
    return None

def fetch_group_members(group_id, max_members=None, delay=0.6, verbose=False, strict=False, min_rank=0):
    """Fetch group members. With `strict`, raise instead of returning a truncated roster.

    A partial page failure used to return a short member list silently, which would publish a
    standing embed missing people. The workflow only skips a merge when a shard artifact is
    missing, so failing here keeps the previous embed intact instead of dropping members.

    If one pool account's page requests keep failing (rate-limited or no response), the roster is
    retried with the next pool account before giving up, so one busy cookie can't empty a source.
    """
    pool = _get_all_cookies()
    cookies = [ck for _, ck in pool[:4]] or [None]
    last_err = None
    for idx, ck in enumerate(cookies):
        try:
            return _fetch_group_members_with(group_id, ck, max_members, delay, verbose, strict, min_rank)
        except RuntimeError as e:
            last_err = e
            if idx + 1 < len(cookies):
                print(f"Group {group_id}: roster incomplete with pool account {idx + 1}, retrying with the next", file=sys.stderr)
                time.sleep(15)
    raise last_err


def _fetch_members_by_role(sess, group_id, min_rank, verbose=False):
    """Members of each role at/above min_rank via /roles/{id}/users. None if roles can't be read."""
    roles_resp = _request_with_backoff(sess, "GET", f"https://groups.roblox.com/v1/groups/{group_id}/roles")
    if roles_resp is None or roles_resp.status_code != 200:
        return None
    members, seen = [], set()
    for role in roles_resp.json().get("roles") or []:
        rank = int(role.get("rank") or 0)
        if rank < min_rank:
            continue
        cursor = ""
        while True:
            params = {"limit": GROUP_PAGE_LIMIT, "sortOrder": "Asc"}
            if cursor:
                params["cursor"] = cursor
            r = _request_with_backoff(sess, "GET",
                                      f"https://groups.roblox.com/v1/groups/{group_id}/roles/{role.get('id')}/users",
                                      params=params)
            if r is None or r.status_code != 200:
                return None  # incomplete role read: let the caller treat the roster as failed
            j = r.json()
            for user in j.get("data", []):
                uid = user.get("userId")
                if uid is None or uid in seen:
                    continue
                seen.add(uid)
                members.append({
                    "userId": uid,
                    "username": user.get("username"),
                    "displayName": user.get("displayName"),
                    "hasVerifiedBadge": user.get("hasVerifiedBadge", False),
                    "role": role.get("name"),
                    "rank": rank,
                    "roleId": role.get("id"),
                })
            cursor = j.get("nextPageCursor") or ""
            if not cursor:
                break
            time.sleep(0.3)
    if verbose:
        print(f"Group {group_id}: read {len(members)} members role by role", file=sys.stderr)
    return members


def _fetch_group_members_with(group_id, ck, max_members, delay, verbose, strict, min_rank=0):
    complete = True
    sess = requests.Session()
    sess.headers.update({"User-Agent":"Mozilla/5.0","Accept":"application/json","Referer":"https://www.roblox.com/"})
    if ck:
        sess.headers.update({"Cookie": f".ROBLOSECURITY={ck}"})
        sess.cookies.set(".ROBLOSECURITY", ck, domain=".roblox.com")
    members=[]
    cursor=""
    page=0
    expected_count = None
    # memberCount for logging and truncation detection
    try:
        r = _request_with_backoff(sess, "GET", f"https://groups.roblox.com/v1/groups/{group_id}")
        if r and r.status_code==200:
            expected_count = r.json().get("memberCount")
            if verbose:
                print(f"Group {group_id} reports {expected_count} members", file=sys.stderr)
    except Exception:
        pass
    while True:
        page+=1
        url = GROUP_API.format(group_id=group_id)
        params={"limit": GROUP_PAGE_LIMIT, "sortOrder":"Asc"}
        if cursor:
            params["cursor"]=cursor
        r = _request_with_backoff(sess, "GET", url, params=params)
        if page == 1 and (r is None or r.status_code != 200):
            # Some groups (e.g. Roblox Presents) reject the plain members listing but still expose
            # members per role. Read the qualifying roles instead, like sync_developer_ids.py does.
            by_role = _fetch_members_by_role(sess, group_id, min_rank, verbose)
            if by_role is not None:
                return by_role
        if not r or r.status_code!=200:
            status = r.status_code if r is not None else "no resp"
            print(f"Group {group_id} page {page} failed {status}", file=sys.stderr)
            complete = False
            break
        j=r.json()
        batch=j.get("data",[])
        if not batch:
            break
        for entry in batch:
            user=entry.get("user",{})
            role=entry.get("role",{})
            members.append({
                "userId": user.get("userId"),
                "username": user.get("username"),
                "displayName": user.get("displayName"),
                "hasVerifiedBadge": user.get("hasVerifiedBadge", False),
                "role": role.get("name"),
                "rank": role.get("rank"),
                "roleId": role.get("id"),
            })
            if max_members and len(members) >= max_members:
                return members[:max_members]
        if verbose:
            print(f"  Page {page}: +{len(batch)} (total {len(members)})", file=sys.stderr)
        cursor=j.get("nextPageCursor")
        if not cursor:
            break
        time.sleep(delay + __import__("random").uniform(-0.1,0.1))
    if verbose:
        print(f"Fetched {len(members)} members for group {group_id}", file=sys.stderr)
    if strict and not max_members:
        # Allow a small drift: memberCount is sampled before paging and people can leave mid-scan.
        truncated = bool(expected_count) and len(members) < expected_count * 0.9
        if not complete or truncated:
            raise RuntimeError(
                f"Group {group_id} roster incomplete: fetched {len(members)} of "
                f"{expected_count if expected_count is not None else 'unknown'} members"
            )
    return members

def filter_group_source_members(members, source):
    """Apply a groupSources entry's optional minRank/roles filters to fetched members."""
    min_rank = int(source.get("minRank", 0) or 0)
    allowed_roles = set(source.get("roles") or [])
    out = []
    for member in members:
        try:
            rank = int(member.get("rank") or 0)
        except (TypeError, ValueError):
            rank = 0
        if rank < min_rank:
            continue
        if allowed_roles and member.get("role") not in allowed_roles:
            continue
        out.append(member)
    return out


def load_tracker_config(tracker_id, return_settings=False):
    p = Path("config/trackers.yaml")
    if not p.exists():
        print(f"{p} not found", file=sys.stderr)
        return (None, {}) if return_settings else None
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    settings = data.get("settings") or {}
    for t in data.get("trackers", []):
        if t.get("id") == tracker_id:
            return (t, settings) if return_settings else t
    print(f"Tracker {tracker_id} not found in {p}", file=sys.stderr)
    return (None, settings) if return_settings else None

def parse_args():
    p=argparse.ArgumentParser(description="Universal Tracker Scanner (group + ID list, sharded)")
    p.add_argument("--tracker", type=str, default="", help="Tracker id from config/trackers.yaml (admin, video-stars, developers)")
    p.add_argument("--group-id", type=int, default=None, help="Group ID (overrides tracker)")
    p.add_argument("--user-ids-file", type=str, default="", help="IDs file (overrides tracker)")
    p.add_argument("--extra-ids", type=str, default="", help="Comma-separated extra IDs")
    p.add_argument("--extra-ids-file", type=str, default="", help="Extra IDs file")
    p.add_argument("--place-id", type=int, default=None, help="Target PlaceId")
    p.add_argument("--universe-id", type=int, default=None, help="Target UniverseId")
    p.add_argument("--json", type=str, default="", help="Output JSON path")
    p.add_argument("--csv", type=str, default="", help="Output CSV path")
    p.add_argument("--shard", type=int, default=None, help="Shard index")
    p.add_argument("--shards", type=int, default=None, help="Total shards")
    p.add_argument("--max-members", type=int, default=None, help="Limit members for testing")
    p.add_argument("--skip-group-sources", action="store_true", help="Skip dynamic groupSources fetch when already synced to idsFile")
    p.add_argument("--verbose", action="store_true", help="Verbose")
    p.add_argument("--user-ids", type=str, default="", help=argparse.SUPPRESS)
    return p.parse_args()

def resolve_tracker(args):
    group_id = args.group_id
    ids_file = args.user_ids_file
    extra_ids = []
    group_sources = []
    place_id = args.place_id
    cfg_universe = None
    settings = {}
    if args.extra_ids:
        for part in args.extra_ids.replace(",", " ").split():
            if part.isdigit():
                extra_ids.append(int(part))
    # `--user-ids` is a hidden alias kept for compatibility; it used to be parsed and ignored.
    if getattr(args, "user_ids", ""):
        for part in str(args.user_ids).replace(",", " ").split():
            if part.isdigit():
                extra_ids.append(int(part))
    if args.extra_ids_file and Path(args.extra_ids_file).exists():
        for line in Path(args.extra_ids_file).read_text().splitlines():
            line=line.strip()
            if line and not line.startswith("#") and line.isdigit():
                extra_ids.append(int(line))
    if args.tracker:
        cfg, settings = load_tracker_config(args.tracker, return_settings=True)
        if not cfg:
            print(f"Failed to load tracker {args.tracker}", file=sys.stderr)
            sys.exit(1)
        if place_id is None:
            place_id = int(settings.get("targetPlaceId", DEFAULT_PLACE_ID))
        if settings.get("targetUniverseId") is not None:
            try:
                cfg_universe = int(settings["targetUniverseId"])
            except (TypeError, ValueError):
                cfg_universe = None
        if group_id is None and "groupId" in cfg:
            group_id = int(cfg["groupId"])
        if not ids_file and cfg.get("idsFile"):
            ids_file = cfg["idsFile"]
        if cfg.get("groupSources") and not args.skip_group_sources:
            group_sources = list(cfg["groupSources"])
        if cfg.get("extraIds"):
            for eid in cfg["extraIds"]:
                try: extra_ids.append(int(eid))
                except: pass
        if cfg.get("extraIdsFile") and Path(cfg["extraIdsFile"]).exists():
            for line in Path(cfg["extraIdsFile"]).read_text().splitlines():
                line=line.strip()
                if line and not line.startswith("#") and line.isdigit():
                    extra_ids.append(int(line))
        any_game = bool(cfg.get("anyGame", False))
    else:
        if place_id is None:
            place_id = DEFAULT_PLACE_ID
        any_game = False
    args._cfg_universe = cfg_universe
    args._cfg_game_name = settings.get("targetGameName")
    args._group_sources = group_sources
    return group_id, ids_file, extra_ids, place_id, any_game

def tracker_main_logic():
    args = parse_args()
    group_id, ids_file, extra_ids, place_id, any_game = resolve_tracker(args)
    verbose = args.verbose
    all_members=[]
    group_members=[]
    if group_id is not None:
        if verbose:
            print(f"Tracker {args.tracker or group_id}: fetching group {group_id}", file=sys.stderr)
        group_members = fetch_group_members(group_id, max_members=args.max_members, delay=0.6, verbose=verbose, strict=True)
        all_members.extend(group_members)
    # Additional groups contribute to the same roster (e.g. a QA team tracked alongside the
    # Admin group). Each source is filtered by its optional minRank/roles before unioning.
    for source in getattr(args, "_group_sources", []) or []:
        try:
            source_group_id = int(source["groupId"])
        except (KeyError, TypeError, ValueError):
            print(f"Ignoring groupSources entry without a valid groupId: {source!r}", file=sys.stderr)
            continue
        if group_id is not None and source_group_id == int(group_id):
            continue
        if verbose:
            print(f"Tracker {args.tracker or group_id}: fetching groupSource {source_group_id}", file=sys.stderr)
        try:
            source_members = fetch_group_members(
                source_group_id,
                max_members=args.max_members,
                delay=0.6,
                verbose=verbose,
                strict=True,
                min_rank=int(source.get("minRank", 0) or 0),
            )
        except RuntimeError as e:
            # The saved idsFile (kept current by sync-developers) still covers this source's members.
            # Without one there is nothing to fall back to, so keep the old fail-closed behavior.
            if not ids_file:
                raise
            print(f"::warning title=groupSource {source_group_id}::{e}; using the saved idsFile for this source", file=sys.stderr)
            continue
        source_members = filter_group_source_members(source_members, source)
        group_members.extend(source_members)
        all_members.extend(source_members)
    file_ids=[]
    if ids_file and Path(ids_file).exists():
        file_ids = load_user_ids(ids_file)
        if args.max_members and len(file_ids) > args.max_members:
            file_ids=file_ids[:args.max_members]
        if verbose:
            print(f"IDS file {ids_file}: {len(file_ids)} IDs", file=sys.stderr)
        # Batched fetch fixes 429 flood: sequential GET 0.05s delay → 28/35 failed -> user(UserID)
        # Use POST /v1/users batch 100 with retry (developer_scanner.fetch_user_infos)
        if file_ids:
            known = {m["userId"] for m in all_members}
            needed = [uid for uid in file_ids if uid not in known]
            if needed:
                try:
                    infos = fetch_user_infos(needed)
                except Exception as e:
                    print(f"batch fetch_user_infos failed {e}, falling back per-uid", file=sys.stderr)
                    infos = {}
                    for uid in needed:
                        infos[uid]=fetch_user_info(uid)
                        time.sleep(0.05)
                for uid in needed:
                    info = infos.get(uid) or fetch_user_info(uid)
                    info.update({"role": "Developer", "rank": 255, "roleId": 0})
                    all_members.append(info)
    if extra_ids:
        if verbose:
            print(f"Extra IDs: {extra_ids}", file=sys.stderr)
        known = {m["userId"] for m in all_members}
        extra_needed = [uid for uid in extra_ids if uid not in known]
        if extra_needed:
            try:
                extra_infos = fetch_user_infos(extra_needed)
            except Exception as e:
                print(f"batch extra_ids fetch failed {e}", file=sys.stderr)
                extra_infos = {uid: fetch_user_info(uid) for uid in extra_needed}
            for uid in extra_needed:
                info = extra_infos.get(uid) or fetch_user_info(uid)
                info.update({"role": "Developer", "rank": 255, "roleId": 0})
                all_members.append(info)
    if not all_members:
        print("No members/IDs found for tracker", file=sys.stderr)
        sys.exit(1)
    # dedup
    seen=set(); uniq_members=[]
    for m in all_members:
        uid=m.get("userId")
        if uid not in seen:
            seen.add(uid); uniq_members.append(m)
    all_members=uniq_members
    print(f"Tracker {args.tracker or 'custom'}: total unique {len(all_members)} (group {len(group_members)} + file {len(file_ids)} + extra {len(extra_ids)})", file=sys.stderr)
    # sharding
    is_sharded = args.shard is not None and args.shards is not None
    if is_sharded:
        total=len(all_members)
        chunk=(total + args.shards - 1)//args.shards
        start=args.shard*chunk
        end=min(start+chunk, total)
        members_slice=all_members[start:end]
        print(f"Shard {args.shard}/{args.shards}: {len(members_slice)}/{total} (indices {start}-{end-1})", file=sys.stderr)
        members_for_presence=members_slice
    else:
        members_for_presence=all_members
    # resolve universe -- not meaningful in any_game mode, where every universe a member is in matters,
    # not one fixed target; game names there are resolved per-person below instead, as they're seen.
    if any_game:
        universe = None
        game_name = None
        if verbose:
            print("any_game mode: tracking every game members are in, not one fixed target", file=sys.stderr)
    else:
        # Only fall back to the built-in universe for the built-in place. For a custom place,
        # an unresolved universe must stay unknown rather than silently comparing against the
        # default game's universe (which could mark a different game's players as target).
        universe = (args.universe_id or resolve_universe_id(place_id)
                    or getattr(args, "_cfg_universe", None)
                    or (DEFAULT_UNIVERSE_ID if int(place_id) == DEFAULT_PLACE_ID else None))
        game_name=resolve_game_name(universe) if universe else None
        game_name=game_name or getattr(args, "_cfg_game_name", None)
        if game_name and verbose:
            print(f'Target game: "{game_name}" Universe {universe}', file=sys.stderr)
    ids_for_presence=[m["userId"] for m in members_for_presence]
    try: _log_cookie_status()
    except Exception as e: print(f"cookie status check failed: {type(e).__name__}", file=sys.stderr)
    # Load per-account followings FIRST (staggered by shard index across parallel runners) so
    # fetch_presences can query each pool account's followed users directly without duplicate fetches.
    headers_for_follow=_cookie_headers()
    pool=_get_all_cookies()
    followings=set()
    account_followings={}
    my_ids=[]
    if pool:
        offset = ((args.shard or 0) * max(1, len(pool) // 3)) % len(pool)
        ordered_pool = pool[offset:] + pool[:offset]
    else:
        ordered_pool = []
    for key, ck in ordered_pool:
        hdr={"Cookie": f".ROBLOSECURITY={ck}"}
        mid=_get_my_id(hdr)
        if mid:
            my_ids.append(mid)
            f=_get_followings(mid, hdr)
            print(f"pool {key} -> my_id {mid} following {len(f)}", file=sys.stderr)
            account_followings[key]=f
            followings.update(f)
    if not pool:
        my_id=_get_my_id(headers_for_follow)
        if my_id:
            my_ids.append(my_id)
            followings=_get_followings(my_id, headers_for_follow)
    if my_ids:
        print(f"Pool {len(pool)} accounts my_ids {my_ids} total unique followings {len(followings)} for isFollowing", file=sys.stderr)
        my_id=my_ids[0]
    else:
        my_id=None
        print("Pool no my_id - unauthenticated", file=sys.stderr)
    _set_pool_followings_hint(pool, account_followings)
    try:
        presences=fetch_presences(ids_for_presence)
    finally:
        _set_pool_followings_hint([], {})
    print(f"Got {len(presences)}/{len(ids_for_presence)} presence responses", file=sys.stderr)
    target=[]; other=[]; offline=[]
    game_name_cache={}  # universeId -> resolved name, any_game mode only (avoid re-resolving per person)
    def _cached_game_name(u):
        if u is None:
            return None
        if u not in game_name_cache:
            game_name_cache[u]=resolve_game_name(u)
        return game_name_cache[u]
    for m in members_for_presence:
        uid=m["userId"]
        pres=presences.get(uid)
        if not pres:
            offline.append({**m, "presenceType": 0, "presenceTypeName":"Offline", "placeId": None, "rootPlaceId": None, "universeId": None, "lastLocation": "", "isFollowing": False, "presence_raw": None})
            continue
        ptype=pres.get("userPresenceType",0)
        place_id_p=pres.get("placeId")
        root_place=pres.get("rootPlaceId")
        univ=pres.get("universeId")
        last_loc=pres.get("lastLocation","")
        is_in_game=(ptype==2)
        is_target=False
        if any_game:
            # Every in-game member is "the target" here -- there's no single game to match against.
            is_target=is_in_game
        elif is_in_game:
            if universe and univ==universe:
                is_target=True
            elif place_id_p==place_id or root_place==place_id:
                is_target=True
        is_following = uid in followings if followings else False
        if not is_following and my_id and len(followings)==0 and ptype==2 and place_id_p is None:
            try:
                ck2=headers_for_follow.get("Cookie","")
                h2={"User-Agent":"Mozilla/5.0","Referer":"https://www.roblox.com/","Accept":"application/json","Cookie": ck2}
                sess2=_seeded_session(ck2) if ck2 else requests.Session()
                r=sess2.get(f"https://friends.roblox.com/v1/users/{my_id}/followings?limit=100&sortOrder=Asc", timeout=10, headers=h2)
                if r.status_code==200 and any(e.get("id")==uid for e in r.json().get("data",[])):
                    is_following=True
                    print(f"per-user isFollowing true for {uid}", file=sys.stderr)
            except: pass
        if not any_game and ptype==2 and place_id_p is None and root_place is None and univ is None and is_following:
            # Profile-scrape fallback for followed hidden users (unfollowed users have hidden profile game too).
            follower_ck = ""
            for k_ck, raw_ck in pool:
                if uid in account_followings.get(k_ck, ()):
                    follower_ck = f".ROBLOSECURITY={raw_ck}"
                    break
            if _profile_shows_hunt(uid, headers_for_follow, target_place_id=place_id, target_universe_id=universe, prefer_cookie=follower_ck):
                print(f"profile scrape: {uid} shows target game via profile", file=sys.stderr)
                place_id_p=place_id
                root_place=place_id
                univ=universe
                last_loc=game_name or (DEFAULT_GAME_NAME if int(place_id)==DEFAULT_PLACE_ID else "")
                is_following=True
                is_target=True
                is_in_game=True
        game_name_p = _cached_game_name(univ) if (any_game and is_in_game) else None
        enriched={**m, "presenceType": ptype, "presenceTypeName": {0:"Offline",1:"Online",2:"InGame",3:"InStudio"}.get(ptype,str(ptype)), "lastLocation": last_loc, "placeId": place_id_p, "rootPlaceId": root_place, "universeId": univ, "gameId": pres.get("gameId"), "gameName": game_name_p, "lastOnline": pres.get("lastOnline"), "isFollowing": is_following, "presence_raw": pres}
        if is_target:
            target.append(enriched)
        elif is_in_game:
            other.append(enriched)
        else:
            offline.append(enriched)
    target.sort(key=lambda x: (x["username"] or "").lower())
    other.sort(key=lambda x: ((x["lastLocation"] or ""), (x["username"] or "").lower()))
    total_members=len(members_for_presence)
    if any_game:
        print(f"In-game (any game): {len(target)} | Offline: {len(offline)} | Total slice {total_members}", file=sys.stderr)
    else:
        print(f"Target Hunt: {len(target)} | Other: {len(other)} | Offline: {len(offline)} | Total slice {total_members}", file=sys.stderr)
    meta_group = group_id if group_id is not None else (f"tracker:{args.tracker}" if args.tracker else "developer_list")
    group_url = f"https://www.roblox.com/communities/{group_id}/" if group_id else ""
    meta={
        "groupId": meta_group,
        "groupSources": [int(src["groupId"]) for src in (getattr(args, "_group_sources", []) or [])
                         if isinstance(src, dict) and str(src.get("groupId", "")).isdigit()],
        "groupUrl": group_url,
        "targetPlaceId": place_id,
        "targetUniverseId": universe,
        "targetGameName": game_name,
        "anyGame": any_game,
        "targetGameUrl": f"https://www.roblox.com/games/{place_id}/",
        "total_members": total_members,
        "full_group_size": len(all_members),
        "elapsed_seconds": 0,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "settings": {"shard": args.shard, "shards": args.shards, "source": args.tracker or "custom", "groupId": group_id, "idsFile": ids_file},
        "shard_metas": [],
    }
    if is_sharded:
        meta["shard_info"]=f"{args.shard}/{args.shards} members {len(members_for_presence)}/{len(all_members)}"
    out={
        "meta": meta,
        "summary": {"total_members": total_members, "target_game_count": len(target), "other_game_count": len(other), "offline_count": len(offline)},
        "target_game_players": target,
        "other_game_players": other,
        "offline_or_website": offline,
    }
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(f"JSON exported to {args.json}", file=sys.stderr)
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w=csv.DictWriter(f, fieldnames=["priority","username","displayName","userId","role","rank","presenceType","presenceTypeName","lastLocation","placeId","rootPlaceId","universeId","profileUrl"])
            w.writeheader()
            for u in target:
                w.writerow({"priority":"TARGET_GAME","username":u.get("username"),"displayName":u.get("displayName"),"userId":u.get("userId"),"role":u.get("role"),"rank":u.get("rank"),"presenceType":u.get("presenceType"),"presenceTypeName":u.get("presenceTypeName"),"lastLocation":u.get("lastLocation"),"placeId":u.get("placeId"),"rootPlaceId":u.get("rootPlaceId"),"universeId":u.get("universeId"),"profileUrl":f"https://www.roblox.com/users/{u.get('userId')}/profile"})
            for u in other:
                w.writerow({"priority":"OTHER_GAME","username":u.get("username"),"displayName":u.get("displayName"),"userId":u.get("userId"),"role":u.get("role"),"rank":u.get("rank"),"presenceType":u.get("presenceType"),"presenceTypeName":u.get("presenceTypeName"),"lastLocation":u.get("lastLocation"),"placeId":u.get("placeId"),"rootPlaceId":u.get("rootPlaceId"),"universeId":u.get("universeId"),"profileUrl":f"https://www.roblox.com/users/{u.get('userId')}/profile"})
        print(f"CSV exported to {args.csv}", file=sys.stderr)
    return 0

def main():
    sys.exit(tracker_main_logic())

if __name__ == "__main__":
    main()
