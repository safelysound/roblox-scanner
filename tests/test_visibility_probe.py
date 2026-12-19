import json
import unittest
from unittest.mock import Mock
import requests
import visibility_probe as vp


class VisibilityProbeTests(unittest.TestCase):
    def session(self, rows=None):
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = {'id': 123, 'name': 'viewer'}
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {'userPresences': rows if rows is not None else [
            {'userId': 42, 'userPresenceType': 2, 'gameId': 'RAW_SERVER_SECRET',
             'placeId': 100, 'universeId': 200, 'lastLocation': 'UNTRUSTED'}]}
        return session

    def test_one_identity_and_one_presence_request_with_allowlisted_output(self):
        session = self.session()
        report = vp.probe('COOKIE_SECRET', [42, 42], session)
        self.assertIsNone(report['error'])
        self.assertEqual(report['viewer']['userId'], 123)
        self.assertTrue(report['targets'][0]['serverVisible'])
        session.get.assert_called_once()
        session.post.assert_called_once_with('https://presence.roblox.com/v1/presence/users',
                                             json={'userIds': [42]}, timeout=15)
        session.close.assert_called_once()
        for secret in ('COOKIE_SECRET', 'RAW_SERVER_SECRET', 'UNTRUSTED'):
            self.assertNotIn(secret, json.dumps(report))

    def test_identity_failure_stops_before_presence(self):
        session = self.session()
        session.get.return_value.status_code = 401
        self.assertEqual(vp.probe('secret', [42], session)['error'], 'identity_http_401')
        session.post.assert_not_called()
        session.close.assert_called_once()

    def test_rate_limit_stops_without_retry(self):
        session = self.session()
        session.post.return_value.status_code = 429
        self.assertEqual(vp.probe('secret', [42], session)['error'], 'presence_http_429')
        session.post.assert_called_once()

    def test_missing_response_is_not_offline(self):
        result = vp.probe('secret', [42], self.session([]))
        self.assertEqual(result['error'], 'incomplete_presence_response')
        self.assertEqual(result['targets'], [{'userId': 42, 'missingFromResponse': True}])

    def test_exception_text_is_not_exported(self):
        session = self.session()
        session.post.side_effect = requests.Timeout('COOKIE_SECRET')
        report = vp.probe('secret', [42], session)
        self.assertEqual(report['error'], 'request_or_schema_error')
        self.assertNotIn('COOKIE_SECRET', json.dumps(report))

    def test_invalid_or_duplicate_rows_fail_closed(self):
        valid = {'userId': 42, 'userPresenceType': 2}
        for rows in ([valid, valid], [{'userId': 99, 'userPresenceType': 2}],
                     [{'userId': 42, 'userPresenceType': 'online'}], ['invalid']):
            with self.subTest(rows=rows):
                report = vp.probe('secret', [42], self.session(rows))
                self.assertEqual(report['error'], 'request_or_schema_error')
                self.assertEqual(report['targets'], [])

    def test_target_bound_checked_before_network(self):
        for ids in ([], list(range(1, 7)), [0], [True]):
            session = self.session()
            with self.assertRaises(ValueError):
                vp.probe('secret', ids, session)
            session.get.assert_not_called()


class ViewerDiscoveryTests(unittest.TestCase):
    def session(self, name, status=200):
        session = Mock()
        session.get.return_value.status_code = status
        session.get.return_value.json.return_value = {'id': 123, 'name': name}
        return session

    def test_finds_username_not_slot_and_deduplicates_cookies(self):
        from unittest.mock import patch
        first = self.session('OtherViewer')
        match = self.session('NeoNova56918')
        factory = Mock(side_effect=[first, match])
        env = {'ROBLOX_COOKIE': 'same', 'ROBLOSECURITY': 'same', 'ROBLOSECURITY_2': 'match'}
        slot, cookie, error = vp.find_viewer('neonova56918', env, factory)
        self.assertEqual((slot, cookie, error), ('ROBLOSECURITY_2', 'match', None))
        self.assertEqual(factory.call_count, 2)
        for session in (first, match):
            session.post.assert_not_called()
            session.close.assert_called_once()

    def test_rate_limit_stops_discovery(self):
        factory = Mock(return_value=self.session('other', 429))
        self.assertEqual(vp.find_viewer('NeoNova56918',
                         {'ROBLOX_COOKIE': 'a', 'ROBLOSECURITY': 'b'}, factory)[2],
                         'identity_rate_limited')
        factory.assert_called_once()

    def test_unmatched_or_unreadable_fails_without_cookie(self):
        session = self.session('other', 401)
        self.assertEqual(vp.find_viewer('NeoNova56918', {'ROBLOX_COOKIE': 'a'},
                                       Mock(return_value=session)),
                         (None, None, 'viewer_not_found_or_unreadable'))

    def test_identity_rechecked_before_presence(self):
        session = self.session('WrongViewer')
        result = vp.probe('secret', [1984844849], session, expected_viewer='NeoNova56918')
        self.assertEqual(result['error'], 'viewer_mismatch')
        session.post.assert_not_called()

    def test_workflow_manual_only_and_untrusted_inputs_are_environment_values(self):
        import yaml
        from pathlib import Path
        # BaseLoader avoids YAML 1.1 treating the key 'on' as a boolean.
        workflow = yaml.load((Path(vp.__file__).parent / '.github/workflows/visibility-probe.yml').read_text(),
                             Loader=yaml.BaseLoader)
        self.assertEqual(set(workflow['on']), {'workflow_dispatch'})
        self.assertEqual(workflow['permissions'], {'contents': 'read'})
        steps = workflow['jobs']['probe']['steps']
        query = steps[-1]
        self.assertNotIn('${{', query['run'])
        self.assertIn('--viewer "$VIEWER"', query['run'])
        self.assertEqual(steps[0]['with']['persist-credentials'], 'false')
