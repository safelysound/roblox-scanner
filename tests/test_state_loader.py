"""Offline shell integration: no GitHub requests or production credentials."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


class StateLoaderTests(unittest.TestCase):
    def run_loader(self, current=0, legacy=2, fail='', payload='{}'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'bin'
            binary.mkdir()
            git = binary / 'git'
            git.write_text('''#!/usr/bin/env python3
import os,sys,json
args=sys.argv[1:]
with open('calls','a') as f: f.write(json.dumps(args)+'\\n')
if args[0]=='ls-remote':
    sys.exit(int(os.environ['LEGACY_RC'] if args[-1].endswith('state-admin') else os.environ['CURRENT']))
if os.environ['FAIL']==args[0]+'_once':
    from pathlib import Path
    marker=Path('failed_once')
    if not marker.exists(): marker.touch(); sys.exit(128)
if args[0]==os.environ['FAIL']:sys.exit(128)
if args[0]=='show':print(os.environ['PAYLOAD'])
''')
            git.chmod(0o755)
            env = dict(os.environ, PATH=str(binary)+os.pathsep+os.environ['PATH'],
                       CURRENT=str(current), LEGACY_RC=str(legacy), FAIL=fail, PAYLOAD=payload,
                       STATE_KEY='admin-0', ID='admin', GITHUB_OUTPUT=str(root/'output'))
            result = subprocess.run(['bash', str(ROOT/'scripts/load_notifier_state.sh')],
                                    cwd=root, env=env, text=True, capture_output=True)
            output = (root/'output').read_text() if (root/'output').exists() else ''
            state = (root/'state/notifier_admin-0.json')
            return result, output, state.read_text() if state.exists() else None, (root/'calls').read_text()

    def test_loaded_state(self):
        result, output, state, _ = self.run_loader(payload='{"pending":{"1":100}}')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('safe_to_persist=true', output)
        self.assertEqual(json.loads(state)['pending'], {'1':100})

    def test_confirmed_absence_allows_seed(self):
        result, output, state, calls = self.run_loader(current=2)
        self.assertEqual(result.returncode, 0)
        self.assertIn('safe_to_persist=true', output)
        self.assertIsNone(state)
        self.assertNotIn('fetch', calls)

    def test_legacy_migration(self):
        result, output, state, calls = self.run_loader(current=2, legacy=0)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(state), {})
        self.assertIn('FETCH_HEAD:notifier_admin.json', calls)
        self.assertIn('safe_to_persist=true', output)

    def test_remote_error_is_not_absence_even_for_legacy_or_timeout(self):
        for current, legacy in ((128,2),(124,2),(2,128),(2,124)):
            with self.subTest(current=current, legacy=legacy):
                result, output, state, calls = self.run_loader(current=current, legacy=legacy)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(output, '')
                self.assertIsNone(state)
                self.assertNotIn('fetch', calls)

    def test_fetch_show_and_invalid_data_fail_without_authorization_or_partial_file(self):
        for fail, payload in (('fetch','{}'),('show','{}'),('', 'bad json'),('', '[]')):
            with self.subTest(fail=fail, payload=payload):
                result, output, state, _ = self.run_loader(fail=fail,payload=payload)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(output, '')
                self.assertIsNone(state)

    def test_workflow_gates_persistence_and_bounds_network_and_checkout(self):
        import yaml
        workflow = yaml.safe_load((ROOT/'.github/workflows/trackers.yml').read_text())
        steps = workflow['jobs']['notify']['steps']
        loader = next(s for s in steps if s.get('id')=='notifier_state')
        self.assertIn('45s bash scripts/load_notifier_state.sh', loader['run'])
        persist = next(s for s in steps if s.get('name')=='Persist notifier state')
        self.assertIn("steps.notifier_state.outputs.safe_to_persist == 'true'", persist['if'])
        self.assertIn('10s git push', persist['run'])
        checkout = next(s for s in steps if s.get('uses','').startswith('actions/checkout'))
        self.assertEqual(checkout['timeout-minutes'], 1)

    def test_transient_fetch_recovers_before_authorizing_persistence(self):
        result, output, state, calls = self.run_loader(fail='fetch_once')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('safe_to_persist=true', output)
        self.assertEqual(json.loads(state), {})
        self.assertEqual(sum(json.loads(line)[0] == 'fetch' for line in calls.splitlines()), 2)
