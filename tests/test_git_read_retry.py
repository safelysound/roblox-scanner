import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / 'scripts/retry_git_read.sh'


class GitReadRetryTests(unittest.TestCase):
    def run_read(self, codes, args=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'git').write_text('''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
p=Path('calls');calls=json.loads(p.read_text()) if p.exists() else []
calls.append(sys.argv[1:]);p.write_text(json.dumps(calls))
print('safe-ref')
codes=json.loads(os.environ['CODES']);sys.exit(codes[min(len(calls)-1,len(codes)-1)])
''')
            (root/'git').chmod(0o755)
            env=dict(os.environ,PATH=tmp+os.pathsep+os.environ['PATH'],CODES=json.dumps(codes))
            result=subprocess.run(['bash',str(SCRIPT)]+(args or ['ls-remote','origin','refs/heads/test']),
                                  cwd=tmp,env=env,text=True,capture_output=True)
            calls=json.loads((root/'calls').read_text()) if (root/'calls').exists() else []
            return result,calls

    def test_success_has_one_request(self):
        result,calls=self.run_read([0])
        self.assertEqual(result.returncode,0)
        self.assertEqual(len(calls),1)

    def test_absence_is_not_retried(self):
        result,calls=self.run_read([2,0])
        self.assertEqual(result.returncode,2)
        self.assertEqual(len(calls),1)

    def test_transient_recovery_preserves_arguments(self):
        for code in (124,128,137):
            args=['-C','local dir','fetch','--depth=1','origin','refs/heads/test']
            result,calls=self.run_read([code,0],args)
            self.assertEqual(result.returncode,0)
            self.assertEqual(calls,[args,args])
            self.assertEqual(result.stdout, "safe-ref\n")

    def test_exhaustion_returns_failure(self):
        result,calls=self.run_read([128])
        self.assertEqual(result.returncode,128)
        self.assertEqual(len(calls),2)

    def test_other_failures_are_not_retried(self):
        result,calls=self.run_read([1,0])
        self.assertEqual(result.returncode,1)
        self.assertEqual(len(calls),1)

    def test_write_and_unknown_commands_are_rejected(self):
        for args in (['push','origin','main'],['checkout','main'],['-C','dir','push'],['-C']):
            result,calls=self.run_read([0],args)
            self.assertEqual(result.returncode,64)
            self.assertEqual(calls,[])
