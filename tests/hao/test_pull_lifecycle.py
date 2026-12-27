"""Run the public CLI from two isolated local processes against the Herdr adapter fixture."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

import test_remote_peer as RP
import test_task_pull as pull


class _PullFixture:
    """Keep the in-process review failure hooks and run the adapter in a child."""
    def setUp(self):
        super().setUp()
        pull.configure(self)
        self.screen = ''

    def _fake(self, which, args, machine=None):
        if machine is not None and which == 'r':
            raise AssertionError('executor initiated remote call')
        if which == 'o' and machine == RP.M:
            if args[:3] == ['pane', 'run', pull.ADAPTER]:
                prefix = 'python3 ' + pull.SCRIPT + ' '
                if not args[3].startswith(prefix):
                    raise AssertionError('unexpected adapter command')
                proc = pull.invoke(self, 'ctl', [args[3][len(prefix):]])
                if proc.returncode:
                    return 8, '', 'adapter rejected'
                self.screen = proc.stdout.decode('ascii')
                return 0, '{}', ''
            if args[:3] == ['pane', 'read', pull.ADAPTER]:
                return 0, self.screen, ''
        return super()._fake(which, args, machine)

    def r_done(self, sid, summary, extra_env=None):
        with mock.patch.object(sys, 'stdin', io.StringIO(summary)):
            return self.run_side('r', ['done', sid, '--summary-stdin', '--share-result', '--json'], extra_env)


def PullCase(name):
    class Fixture(_PullFixture, RP.RemotePeerCase):
        pass
    return Fixture(name)


class TestPullLifecycle(unittest.TestCase):
    def setUp(self):
        self.f = RP.RemotePeerCase('runTest')
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        pull.configure(self.f)
        self.spec = {'objective': 'Reconcile synthetic rows', 'constraints': ['Read only'],
                     'scope': 'A(1,1) B(2,1)', 'deliverables': ['Differences'],
                     'acceptance': ['All rows checked', 'Net verified']}

    def call(self, side, args, data=b'', expected=0):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        p = pull.invoke(self.f, side, [*args, '--json'], data)
        self.assertEqual(p.returncode, expected, (args, p.stdout, p.stderr))
        return json.loads(p.stdout) if p.stdout else {}

    def ask(self, *args, expected=0):
        return self.call('o', ['ask', RP.R_PANE, '--machine', RP.M, *args],
                         self.spec if '--task' in args else b'', expected)

    def wait(self, sid, expected=0):
        return self.call('o', ['wait', RP.R_PANE, sid, '--machine', RP.M,
                               '--timeout', '5'], expected=expected)

    def stage(self, sid, data=b'B -1, net -1'):
        return self.call('r', ['done', sid, '--summary-stdin', '--share-result'], data)

    def test_pull_lifecycle(self):
        task = self.ask('--task')
        sid = task['shortid']
        origin = self.f.o_record(sid)
        self.assertEqual(origin['receipt_version'], 2)
        self.assertEqual(origin['task_spec'], self.spec)
        self.assertEqual(origin['status'], 'running')
        self.assertEqual(self.stage(sid)['status'], 'ready')
        self.assertEqual(self.f.o_record(sid), origin)
        result = self.wait(sid)
        self.assertEqual(result['summary'], 'B -1, net -1')
        self.assertEqual(result['reply_to'], task['card_id'])
        self.assertEqual(result['review_state'], 'pending_review')
        self.wait(sid, 3)
        record = self.f.o_record(sid)
        self.assertEqual(record['status'], 'consumed')
        self.assertNotIn('summary', record)
        remote = json.loads(Path(self.f.r_registry_path(sid)).read_text())
        self.assertEqual(remote['status'], 'acked')
        self.assertNotIn('summary', remote)
        self.call('o', ['review', sid, 'accept'], {'checks': [
            {'id': 'A1', 'state': 'verified', 'evidence_ref': 'rows'},
            {'id': 'A2', 'state': 'verified', 'evidence_ref': 'net'}]})
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)

    def test_executor_cannot_dispatch_or_claim(self):
        task = self.ask('--task')
        sid = task['shortid']
        for args in (['ask', RP.R_PANE, 'forward'], ['say', RP.R_PANE, 'forward'],
                     ['wait', RP.R_PANE, sid], ['review', sid, 'accept'],
                     ['done', sid, '--summary', 'ordinary']):
            with self.subTest(command=args[0]):
                self.call('r', args, expected=11)
        self.assertEqual(self.f.o_record(sid)['status'], 'running')
        self.assertEqual(self.stage(sid)['status'], 'ready')
        self.wait(sid)

    def test_plain_task_does_not_use_reverse_transport(self):
        task = self.ask(json.dumps(self.spec))
        sid = task['shortid']
        self.assertEqual(self.f.o_record(sid)['receipt_version'], 2)
        self.stage(sid)
        result = self.wait(sid)
        self.assertEqual(result['summary'], 'B -1, net -1')
        self.assertNotIn('review_state', result)

    def test_missing_config_refuses_structured_dispatch(self):
        (Path(self.f.o_domain) / 'herdr-pull.json').unlink()
        self.ask('--task', expected=11)
        self.ask(json.dumps(self.spec), expected=11)
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertFalse(list(Path(self.f.o_state).glob('*.json')))

    def test_rework_keeps_original_card_and_releases_executor(self):
        task = self.ask('--task')
        sid = task['shortid']
        self.stage(sid, b'Net -1 only')
        self.wait(sid)
        decision = {'checks': [{'id': 'A1', 'state': 'failed'},
                               {'id': 'A2', 'state': 'verified', 'evidence_ref': 'net'}],
                    'reason': 'Supply signed row differences'}
        second = self.call('o', ['review', sid, 'rework'], decision)
        child = second['new_shortid']
        self.assertEqual(self.f.o_record(child)['task_spec'], self.spec)
        self.assertEqual(self.f.o_record(child)['parent_sid'], sid)
        self.assertEqual(self.stage(child)['status'], 'ready')
        result = self.wait(child)
        self.assertEqual(result['round'], 2)
        self.assertEqual(result['root_card_id'], task['card_id'])
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 2)
