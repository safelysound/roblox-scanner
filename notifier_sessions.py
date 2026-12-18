"""Notifier session state and detection, independent of Roblox/Discord transport.

Extracted without changing decision rules or persisted state representation.
The caller supplies presence observations and acknowledges successful delivery
by removing pending entries, as before. No network clients or polling loops live
in this module.
"""
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from pathlib import Path

PENDING_MAX_AGE = 600     # drop unsent pending entry after 10 minutes
STATE_MAX_STALE = 900     # older than 15 minutes -> silent reseed


# Diagnostic correlation is deliberately process-local: no persistent secrets or
# cross-run identifiers are added to session state or workflow configuration.
_FINGERPRINT_KEY = secrets.token_bytes(32)
_FINGERPRINT_SCOPE = secrets.token_hex(8)


def server_fingerprint(job):
    """Opaque correlation token, not a joinable server ID or privacy guarantee."""
    if not job:
        return None
    return hmac.new(_FINGERPRINT_KEY, str(job).encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def is_hunt(p, place_id, universe_id, any_game=False):
    """True when presence record `p` is in-game in the target game/universe (or any game if any_game)."""
    if not p or p.get("userPresenceType") != 2:
        return False
    if any_game:
        return bool(p.get("placeId") or p.get("rootPlaceId") or p.get("universeId"))
    if universe_id and p.get("universeId") == universe_id:
        return True
    return place_id in (p.get("placeId"), p.get("rootPlaceId"))


# ---------------------------------------------------------------- state / join detection

LOAD_INFO = {"result": "not loaded", "age": None}


def fresh_state():
    return {
        "hunt": {},
        "pending": {},
        "last_job": {},
        "last_place": {},
        "target": None,
        "updated": 0,
        "members": [],
        "members_ts": 0,
        "members_sig": None,
        "followers": {},
        "followers_accts": [],
        "followers_ts": 0,
    }


def load_state(path, target_sig=None, target_ids=None, shard=0, shards=1, grace=180):
    """Load persisted state, pruning to `target_ids` on target change and to `uid % shards == shard`."""
    try:
        st = json.loads(Path(path).read_text(encoding="utf-8"))
        st["hunt"] = {int(k): float(v) for k, v in st.get("hunt", {}).items() if int(k) % shards == shard}
        st["pending"] = {int(k): float(v) for k, v in st.get("pending", {}).items() if int(k) % shards == shard}
        st["last_job"] = {int(k): v for k, v in st.get("last_job", {}).items() if int(k) % shards == shard}
        st["last_place"] = {int(k): v for k, v in st.get("last_place", {}).items() if int(k) % shards == shard}
        st["delivery_retries"] = {int(k): v for k, v in st.get("delivery_retries", {}).items() if int(k) % shards == shard}
        st["followers"] = {int(k): v for k, v in (st.get("followers") or {}).items()}
        st.setdefault("followers_accts", [])
        st.setdefault("followers_ts", 0)
        st.setdefault("members", [])
        st.setdefault("members_ts", 0)
        st.setdefault("members_sig", None)
    except (OSError, ValueError):
        LOAD_INFO.update(result="none (fresh start)", age=None)
        st = fresh_state()
        st["target"] = target_sig
        st["shards"] = shards
        return st, False

    age = time.time() - st.get("updated", 0)
    prev_shards = st.get("shards")
    # State written before sharding existed has no "shards" key. Treat that as a legacy
    # single-shard state and migrate it (pruning below) instead of silently re-seeding,
    # which would lose the in-game baseline and re-announce everyone already playing.
    if age > STATE_MAX_STALE or (prev_shards is not None and prev_shards != shards):
        reason = "STALE (reseeded silently)" if age > STATE_MAX_STALE else f"SHARDS {prev_shards}->{shards} (reseeded silently)"
        log(f"state {reason}")
        LOAD_INFO.update(result=reason, age=age)
        fresh = fresh_state()
        fresh["members"] = st.get("members", [])
        fresh["members_ts"] = st.get("members_ts", 0)
        fresh["members_sig"] = st.get("members_sig")
        fresh["followers"] = st.get("followers", {})
        fresh["followers_accts"] = st.get("followers_accts", [])
        fresh["followers_ts"] = st.get("followers_ts", 0)
        fresh["target"] = target_sig
        fresh["shards"] = shards
        return fresh, False

    LOAD_INFO.update(result="loaded", age=age)
    st["shards"] = shards  # persist the migrated/confirmed shard count
    now = time.time()
    prev_target = st.get("target")
    if target_sig and prev_target != target_sig:
        keep = {uid for uid in st["hunt"] if not target_ids or st["last_place"].get(uid) in target_ids}
        st["hunt"] = {uid: now for uid in keep}
        st["pending"] = {uid: t for uid, t in st["pending"].items() if uid in keep}
        st["delivery_retries"] = {}  # Never carry delivery retries into another target.
        st["last_job"] = {uid: j for uid, j in st["last_job"].items() if uid in keep}
        st["last_place"] = {uid: p for uid, p in st["last_place"].items() if uid in keep}
        st["target"] = target_sig
        log(f"target changed ({prev_target} -> {target_sig}): retained {len(keep)} matching session(s)")
    # Do NOT refresh every `hunt` timestamp to `now` here.  A user is stamped every sweep they
    # are actually seen, so a continuously-in-game user already has a timestamp from the end of
    # the previous run.  Rewriting them here made every previously-seen admin look "seen 15s ago"
    # even after being offline for hours, so `detect()` could never take its `now - last > grace`
    # branch and returning users were silently treated as never having left.
    #
    # Exception: if the previous run is older than `grace` (a skipped/late scheduler tick), clamp
    # the loaded timestamps into the last grace/2 seconds once.  Without this, a single missed
    # tick would make every continuous player look like a returning join and cause a mass ping.
    # Normal 5-minute cadence loads state at age ~15-30s, so this does not run day to day.
    if age > grace:
        floor = now - grace / 2
        st["hunt"] = {uid: max(t, floor) for uid, t in st["hunt"].items()}
        log(f"state gap {age:.0f}s > grace {grace}s: clamped last-seen times to avoid false rejoins")
    return st, True


def save_state(path, st):
    st["updated"] = time.time()
    out = dict(st)
    if isinstance(out.get("followers"), dict):
        out["followers"] = {str(k): v for k, v in out["followers"].items()}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = f"{path}.tmp"
    Path(tmp).write_text(json.dumps(out), encoding="utf-8")
    os.replace(tmp, path)


def detect(st, in_hunt, now, seeded, grace, wait_for_job, immediate_no_job=None, prune=True,
           diagnostics=None):
    """Update state from users currently in target game; return uids ready to announce."""
    ready = []
    st.setdefault("last_job", {})
    st.setdefault("last_place", {})
    retries = st.setdefault("delivery_retries", {})
    for uid in list(retries):
        if now - retries[uid]["created"] > PENDING_MAX_AGE or uid not in st["pending"]:
            retries.pop(uid, None)
            st["pending"].pop(uid, None)
    for uid, p in in_hunt.items():
        last = st["hunt"].get(uid)
        job = p.get("gameId")
        place = p.get("universeId") or p.get("rootPlaceId") or p.get("placeId")
        prev_job = st["last_job"].get(uid)
        prev_place = st["last_place"].get(uid)
        st["hunt"][uid] = now
        if not seeded:
            if job:
                st["last_job"][uid] = job
            if place:
                st["last_place"][uid] = place
            continue
        same_place = (not place or not prev_place or place == prev_place)
        retry = retries.get(uid)
        if retry:
            if job and job != retry["job"] or place and retry.get("place") and place != retry["place"]:
                # A newer observed session supersedes the undelivered event.
                retries.pop(uid, None)
                st["pending"].pop(uid, None)
            else:
                # Only resend when the exact failed session is still observable.
                if job == retry["job"] and now >= retry["nextAttempt"]:
                    ready.append(uid)
                continue
        # Same server ID is only proof of a continuing session while we have seen the user
        # recently.  If they disappeared for longer than the grace window, this is a rejoin into
        # the same (still-alive) server and should produce an alert rather than being ignored.
        if job and prev_job and job == prev_job and same_place and last is not None and now - last <= grace:
            if place:
                st["last_place"][uid] = place
            continue
        if prev_job is None and not job and last is not None and now - last <= grace and same_place and uid not in st["pending"]:
            # Already announced earlier without visible job ID (VIP/Joins-Off session continuing)
            continue
        if diagnostics is not None:
            # Diagnostic evidence only: do not infer a departure from missing
            # observations, and never retain raw server IDs in these records.
            if job and prev_job and job != prev_job:
                reason = "server_changed"
            elif place and prev_place and place != prev_place:
                reason = "game_changed"
            elif last is None:
                reason = "first_observation"
            elif now - last > grace:
                reason = "observation_gap"
            else:
                reason = "pending_from_previous_observation"
            if uid not in st["pending"] or reason == "server_changed" or uid not in diagnostics:
                diagnostics[uid] = {
                    "reason": reason,
                    "observationGapSeconds": round(now - last, 3) if last is not None else None,
                    "sameKnownServer": bool(job and prev_job and job == prev_job),
                    "serverVisible": bool(job),
                    "fingerprintScope": _FINGERPRINT_SCOPE,
                    "previousServerFingerprint": server_fingerprint(prev_job),
                    "currentServerFingerprint": server_fingerprint(job),
                    "previousObservedAt": last,
                    "observedAt": now,
                }

        if job and prev_job and job != prev_job:
            st["pending"][uid] = now
        elif place and prev_place and place != prev_place:
            st["pending"].setdefault(uid, now)
        elif last is None or now - last > grace:
            st["pending"].setdefault(uid, now)
        elif place and prev_place is None:
            st["last_place"][uid] = place

        first = st["pending"].get(uid)
        job_confirmed_unseeable = bool(immediate_no_job and uid in immediate_no_job)
        if first is not None and (job or job_confirmed_unseeable or now - first >= wait_for_job):
            ready.append(uid)
            if job:
                st["last_job"][uid] = job
            elif prev_job and place and prev_place and place != prev_place:
                st["last_job"].pop(uid, None)
            if place:
                st["last_place"][uid] = place

    if prune:
        for uid in [u for u, t in st["pending"].items() if now - t > PENDING_MAX_AGE]:
            del st["pending"][uid]
        for uid in [u for u, t in st["hunt"].items() if now - t > 86400]:
            del st["hunt"][uid]
        for uid in [u for u in list(st["last_job"]) if u not in st["hunt"]]:
            del st["last_job"][uid]
        for uid in [u for u in list(st["last_place"]) if u not in st["hunt"]]:
            del st["last_place"][uid]
    if diagnostics is not None:
        for uid in list(diagnostics):
            if uid not in st["pending"]:
                diagnostics.pop(uid, None)
    return ready


