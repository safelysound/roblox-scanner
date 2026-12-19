#!/usr/bin/env python3
"""One-shot presence observation with an explicitly selected viewer; no retries."""
import argparse
import json
import os
import re
import sys
import time

import requests

SLOTS = ('ROBLOX_COOKIE', 'ROBLOSECURITY') + tuple(f'ROBLOSECURITY_{i}' for i in range(1, 21))


def probe(cookie, targets, session=None, expected_viewer=None):
    targets = list(dict.fromkeys(targets))
    if not targets or len(targets) > 5 or any(type(uid) is not int or uid <= 0 for uid in targets):
        raise ValueError('Supply one to five positive user IDs')
    report = {'observedAt': time.time(), 'viewer': None, 'targets': [], 'error': None}
    session = session or requests.Session()
    session.cookies.set('.ROBLOSECURITY', cookie, domain='.roblox.com')
    try:
        identity = session.get('https://users.roblox.com/v1/users/authenticated', timeout=15)
        if identity.status_code != 200:
            report['error'] = f'identity_http_{identity.status_code}'
            return report
        data = identity.json()
        viewer_id = data['id']
        if type(viewer_id) is not int or viewer_id <= 0 or not isinstance(data['name'], str):
            raise ValueError('invalid identity')
        report['viewer'] = {'userId': viewer_id, 'username': data['name']}
        if expected_viewer and data['name'].casefold() != expected_viewer.casefold():
            report['error'] = 'viewer_mismatch'
            return report
        response = session.post('https://presence.roblox.com/v1/presence/users',
                                json={'userIds': targets}, timeout=15)
        if response.status_code != 200:
            report['error'] = f'presence_http_{response.status_code}'
            return report
        rows = response.json()['userPresences']
        if not isinstance(rows, list):
            raise ValueError('invalid presence')
        by_id = {}
        for row in rows:
            uid = row['userId']
            if type(uid) is not int or uid not in targets or uid in by_id:
                raise ValueError('unexpected or duplicate user')
            kind = row['userPresenceType']
            if type(kind) is not int or kind not in (0, 1, 2, 3):
                raise ValueError('invalid presence type')
            # Do not export raw job IDs, location strings or arbitrary API content.
            clean = {'userId': uid, 'presenceType': kind,
                     'serverVisible': isinstance(row.get('gameId'), str) and bool(row['gameId'])}
            for field in ('placeId', 'rootPlaceId', 'universeId'):
                value = row.get(field)
                clean[field] = value if type(value) is int and value > 0 else None
            by_id[uid] = clean
        report['targets'] = [by_id.get(uid, {'userId': uid, 'missingFromResponse': True}) for uid in targets]
        if len(by_id) != len(targets):
            report['error'] = 'incomplete_presence_response'
    except (requests.RequestException, ValueError, KeyError, TypeError):
        report['error'] = 'request_or_schema_error'
    finally:
        session.close()
    return report


def find_viewer(username, environ=None, session_factory=requests.Session):
    """Identity reads only; never query target presence using unmatched accounts."""
    environ = os.environ if environ is None else environ
    seen = set()
    for slot in SLOTS:
        cookie = re.sub(r'^\.ROBLOSECURITY=', '', environ.get(slot, '').strip()).strip().rstrip(';')
        if not cookie or cookie in seen:
            continue
        seen.add(cookie)
        session = session_factory()
        session.cookies.set('.ROBLOSECURITY', cookie, domain='.roblox.com')
        try:
            response = session.get('https://users.roblox.com/v1/users/authenticated', timeout=10)
            # Stop the entire discovery on throttling rather than rotate credentials.
            if response.status_code == 429:
                return None, None, 'identity_rate_limited'
            if response.status_code != 200:
                continue
            data = response.json()
            if (isinstance(data.get('name'), str) and type(data.get('id')) is int
                    and data['id'] > 0 and data['name'].casefold() == username.casefold()):
                return slot, cookie, None
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            continue
        finally:
            session.close()
    return None, None, 'viewer_not_found_or_unreadable'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--slot', choices=SLOTS)
    group.add_argument('--viewer', help='Find this exact username among configured pool identities')
    parser.add_argument('--user', type=int, action='append', required=True)
    args = parser.parse_args(argv)
    if not 1 <= len(set(args.user)) <= 5 or any(uid <= 0 for uid in args.user):
        parser.error('Supply one to five positive user IDs')
    if args.viewer and not re.fullmatch(r'[A-Za-z0-9_]{3,20}', args.viewer):
        parser.error('Invalid viewer username')
    if args.viewer:
        slot, cookie, error = find_viewer(args.viewer)
        if error:
            print(json.dumps({'error': error}))
            return 2
    else:
        slot = args.slot
        cookie = os.environ.get(slot, '').strip()
        if not cookie:
            print('Selected credential slot is not configured', file=sys.stderr)
            return 1
        cookie = re.sub(r'^\.ROBLOSECURITY=', '', cookie).strip().rstrip(';')
    report = probe(cookie, args.user, expected_viewer=args.viewer)
    report['slot'] = slot
    print(json.dumps(report, sort_keys=True))
    return 2 if report['error'] else 0


if __name__ == '__main__':
    sys.exit(main())
