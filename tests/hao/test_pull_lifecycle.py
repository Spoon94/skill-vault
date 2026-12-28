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
        return self.call('o', ['ask', RP.R_PANE, *args, '--machine', RP.M],
                         self.spec if '--task' in args else b'', expected)

    def wait(self, sid, expected=0):
        return self.call('o', ['wait', RP.R_PANE, sid, '--machine', RP.M,
                               '--timeout', '10'], expected=expected)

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

    def test_both_role_preflights_then_synthetic_pull(self):
        def snapshot():
            root = Path(self.f.tmp.name)
            state = {}
            for path in sorted(root.rglob('*')):
                st = path.lstat()
                data = None
                if path.is_file() and not path.is_symlink():
                    data = path.read_bytes()
                state[str(path.relative_to(root))] = (
                    st.st_mode, st.st_size, st.st_mtime_ns, data)
            return state

        def preflight(side, argv):
            original_fake = self.f._fake
            machines = []

            def wrapped_fake(which, args, machine=None):
                machines.append(machine)
                if tuple(args) == ('pane', 'read', '--help'):
                    return (0, 'Options: --source recent-unwrapped --lines N', '')
                return original_fake(which, args, machine)

            def fake_subprocess(cmd, *args, **kwargs):
                self.assertEqual(kwargs, {
                    'capture_output': True, 'text': True, 'timeout': 5})
                replies = {
                    ('python3', '--version'): 'Python 3.9.6\n',
                    ('herdr', '--version'): 'herdr 0.9.5\n',
                }
                key = tuple(cmd)
                self.assertIn(key, replies)
                return mock.Mock(returncode=0, stdout=replies[key], stderr='')

            with mock.patch.object(self.f, '_fake',
                                   side_effect=wrapped_fake), \
                    mock.patch.object(RP.hao.subprocess, 'run',
                                      side_effect=fake_subprocess):
                rc, out, err = self.f.run_side(side, argv)
            return rc, out, err, machines

        before = snapshot()
        rc, out, err, origin_machines = preflight(
            'o', ['doctor', '--task-pull', '--machine', RP.M,
                  '--target', RP.R_PANE, '--json'])
        self.assertEqual(rc, 0, (out, err))
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertIs(payload.get('ok'), True)
        origin_items = {(x['side'], x['check']): x for x in payload['items']}
        for key in (('origin', 'trust_binding'), ('origin', 'pairing_config'),
                    ('executor', 'trust_binding'),
                    ('origin', 'component_version')):
            self.assertEqual(origin_items[key]['status'], 'pass', key)
        self.assertEqual(origin_items['executor', 'component_version']['status'],
                         'unverified')
        self.assertEqual(
            origin_items['executor', 'component_version']['reason'],
            'remote_version_requires_local_check')
        self.assertEqual(before, snapshot())

        rc, out, err, executor_machines = preflight(
            'r', ['doctor', '--task-pull', '--json'])
        self.assertEqual(rc, 0, (out, err))
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertIs(payload.get('ok'), True)
        executor_items = {(x['side'], x['check']): x for x in payload['items']}
        self.assertEqual(executor_items['origin', 'trust_binding']['status'],
                         'unverified')
        self.assertEqual(executor_items['origin', 'pairing_config']['status'],
                         'unverified')
        self.assertEqual(executor_items['executor', 'pairing_config']['status'],
                         'pass')
        self.assertEqual(executor_items['executor', 'trust_binding']['status'],
                         'pass')
        self.assertEqual(executor_items['origin', 'component_version']['status'],
                         'pass')
        self.assertEqual(executor_items['executor', 'component_version']['status'],
                         'pass')
        self.assertTrue(all(m is None for m in executor_machines),
                        executor_machines)
        self.assertTrue(origin_machines)
        self.assertEqual(before, snapshot())

        task = self.ask('--task')
        sid = task['shortid']
        self.assertEqual(self.stage(sid)['status'], 'ready')
        result = self.wait(sid)
        self.assertEqual(result['summary'], 'B -1, net -1')
