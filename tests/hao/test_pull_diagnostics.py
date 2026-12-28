"""Task pull diagnostics on isolated synthetic peers (stub-verified only)."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import unittest
from unittest import mock

from test_domain_diagnostics import COMM_KEYS
from test_pull_lifecycle import PullCase
import test_remote_peer as RP
from test_task_pull import ADAPTER, SCRIPT


HAO = RP.hao
REMOTE = ['--machine', RP.M]
TARGET = ['--target', RP.R_PANE]
MATRIX = [(False, False), (True, False), (False, True), (True, True)]
CONFIGURED = 'configured_unverified'
MISSING = 'not_configured'
REQUIRED = {
    'origin': ('component_version', 'trust_binding', 'pairing_config',
               'question_pairing_config'),
    'executor': ('component_version', 'trust_binding', 'pairing_config'),
    'adapter': ('adapter_pane', 'readback_source', 'readback_capacity'),
}
# Captured on b7c66bb for both values of v2. Only v1 determines these fields.
QUESTION = {
    False: dict(mode='default', route='remote_peer', can_say=True, can_ask=False,
                say_reason='ready', ask_reason='receipt_not_paired',
                repair_side='channel', transport='unavailable', evidence='checked'),
    True: dict(mode='default', route='remote_peer', can_say=True, can_ask=True,
               say_reason='ready', ask_reason='ready',
               repair_side='none', transport='paired', evidence='checked'),
}
CARD = ('{"objective":"Compute signed differences for three synthetic rows",'
        '"scope":"Pairs (planned,actual) in items: P1(10,10), P2(7,5), P3(4,6)",'
        '"deliverables":["Row IDs with signed differences and net difference"],'
        '"acceptance":["All differing rows listed once with correct sign",'
        '"Net difference equals sum of row differences"],'
        '"constraints":["Subtract planned from actual in items",'
        '"Read-only: use only card rows","Do not publish"]}')
RESULT = """Scope: synthetic rows P1 P2 P3 from original card only
Differences: P2 -2 items, P3 +2 items
Net: 0 items
Evidence: P1 10-10=0; P2 5-7=-2; P3 6-4=2; sum -2+2=0
Unverified: live records not queried (out of scope)"""


def snapshot(root):
    files = {}
    for path in [root, *root.rglob('*')]:
        st = path.lstat()
        data = (path.read_bytes() if stat.S_ISREG(st.st_mode) else
                os.readlink(path) if stat.S_ISLNK(st.st_mode) else None)
        files[str(path.relative_to(root))] = (st.st_mode, st.st_mtime_ns, data)
    return files


class TestPullDiagnostics(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        env = {}
        for key in ('HOME', 'TMPDIR', 'XDG_STATE_HOME', 'HAO_STATE_DIR',
                    'HAO_TRUST_DIR', 'PATH'):
            path = self.root / key
            path.mkdir(mode=0o700)
            env[key] = str(path)
        stack.enter_context(mock.patch.dict(os.environ, env, clear=True))
        stack.enter_context(mock.patch.object(tempfile, 'tempdir', env['TMPDIR']))
        self.f = PullCase('runTest')
        self.f.setUp()
        stack.callback(self.f.tearDown)
        self.led = HAO._load_module('hao_ledger', 'ledger.py')
        self.domain = Path(self.f.o_domain)
        self.v1 = self.domain / 'receipt-pairings.json'
        self.v2 = self.domain / 'herdr-pull.json'
        self.config = json.loads(self.v2.read_bytes())
        entry = self.config['remotes'][RP.M]
        self.marker = 'synthetic-' + secrets.token_hex(8)
        self.private = (self.marker, str(self.root), RP.O_PEER, RP.R_PEER, SCRIPT,
                        entry['key'], entry['adapter_terminal_id'], '"self_peer"', '"remotes"')
        self.help = (0, 'Options: --source recent-unwrapped --lines N', '')
        self.offline = False
        self.no_layout = False
        self.unreadable = None
        self.calls = []
        self.f.write_json_600(Path(self.f.o_state) / '.synthetic-canary',
                              {'status': 'done', 'summary': self.marker})
        self.failures = []
        self.original = self.f._fake
        stack.enter_context(mock.patch.object(self.f, '_fake', self.backend))
        stack.enter_context(mock.patch.object(HAO, 'pane_processes', return_value=[]))
        stack.enter_context(mock.patch.object(HAO, 'pane_waiters', return_value=[]))
        stack.enter_context(mock.patch.object(HAO.subprocess, 'run', self.version))
        for obj, name in ((HAO.subprocess, 'Popen'), (self.f.receipt_mod(), 'rpc_call'),
                          (HAO._pull_module(), 'exchange')):
            stack.enter_context(mock.patch.object(obj, name, side_effect=self.forbid(name)))

    def forbid(self, name):
        def reject(*args, **kwargs):
            self.failures.append(name)
            raise AssertionError(name)
        return reject

    def version(self, argv, *args, **kwargs):
        if tuple(argv) not in (('python3', '--version'), ('herdr', '--version')):
            self.forbid('unexpected process')()
        version = 'Python 3.11.0' if argv[0] == 'python3' else 'herdr 0.9.5'
        return mock.Mock(returncode=0, stdout=version + '\n', stderr='')

    def backend(self, side, args, machine=None):
        a = tuple(args)
        self.calls.append((machine, a))
        if a == ('--version',):
            return 0, 'herdr 0.9.5', ''
        help_call = a == ('pane', 'read', '--help')
        if not help_call and a[:2] not in {
                ('machine', 'list'), ('machine', 'status'), ('pane', 'get'),
                ('pane', 'list'), ('agent', 'list'),
                ('agent', 'get'), ('pane', 'layout')}:
            self.forbid('unexpected Herdr operation')()
        if (self.offline and (machine or a[0] == 'machine')
                or self.no_layout and a[:2] == ('pane', 'layout')
                or self.unreadable and a[:3] == ('pane', 'get', self.unreadable)):
            return 8, '', self.marker
        if help_call:
            return self.help
        return self.original(side, args, machine)

    def cli(self, argv, side='o', env=None, rc=0, readonly=True):
        self.calls.clear()
        before = snapshot(self.root) if readonly else None
        with ExitStack() as stack:
            if readonly:
                for obj, name in [(self.led.Ledger, 'cleanup'), (HAO, '_tidy_cancelled')] + [
                        (self.led, n) for n in ('ensure_domain_manifest', 'ensure_task_dir',
                                                'write_trust_bindings', 'record_revoked_grant',
                                                'write_trust_pending_marker', '_write_domain_manifest',
                                                'write_locator_pointer', 'write_origin_locator',
                                                'remove_locator_pointer', 'remove_origin_locator')]:
                    stack.enter_context(mock.patch.object(obj, name, side_effect=self.forbid(name)))
            code, out, err = self.f.run_side(side, argv, env)
        self.assertEqual(self.failures, [])
        if readonly:
            self.assertTrue(before == snapshot(self.root), 'diagnostic changed filesystem')
        self.assertEqual(code, rc, argv[0])
        for secret in self.private:
            self.assertFalse(secret in out + err, 'configuration or backend data leaked')
        if '--task-pull' in argv:
            for identifier in (RP.O_PANE, RP.R_PANE, ADAPTER, RP.M, RP.O_CALLER_GRANT,
                               RP.O_TARGET_GRANT, 'sess-o-caller', 'sess-r-target'):
                self.assertFalse(identifier in out + err, 'diagnostic included an identifier')
        return out

    def payload(self, argv, **kwargs):
        out = self.cli([*argv, '--json'], **kwargs)
        try:
            obj = json.loads(out)
        except ValueError:
            self.fail('expected exactly one JSON object')
        self.assertIsInstance(obj, dict)
        return obj

    def pull_state(self, obj, expected, doctor=False):
        self.assertTrue('task_pull' in obj, 'missing task channel status')
        data = obj['task_pull']
        self.assertIsInstance(data, dict)
        keys = {'state', 'configured', 'end_to_end', 'reason'}
        if doctor:
            keys.add('ready_for_dispatch')
            self.assertIs(data.get('ready_for_dispatch'), False)
        self.assertEqual(set(data), keys)
        self.assertEqual(data['state'], expected)
        self.assertIs(data['configured'], expected == CONFIGURED)
        self.assertEqual(data['end_to_end'], 'unverified')
        self.assertIsInstance(data['reason'], str)
        self.assertRegex(data['reason'], r'^[a-z][a-z0-9_]{1,31}\Z')
        self.assertEqual(HAO._sanitize_status_trust_info(data), data)
        return data

    def doctor(self, expected, args=(), **kwargs):
        obj = self.payload(['doctor', '--task-pull', *args], **kwargs)
        self.assertIs(obj.get('ok'), True)
        state = self.pull_state(obj, expected, doctor=True)
        if expected == MISSING and '--machine' in args and self.v2.exists():
            self.assertEqual(state['reason'], 'target_not_paired')
        self.assertIsInstance(obj.get('items'), list)
        items = {}
        for item in obj['items']:
            self.assertIsInstance(item, dict)
            self.assertEqual(set(item), {'side', 'check', 'status', 'reason', 'next'})
            for value in item.values():
                self.assertIsInstance(value, str)
            self.assertIn(item['side'], REQUIRED)
            self.assertIn(item['status'], ('pass', 'fail', 'unverified'))
            self.assertRegex(item['reason'], r'^[a-z][a-z0-9_]{1,39}\Z')
            self.assertTrue(item['next'].strip())
            self.assertLessEqual(len(item['next']), 120)
            self.assertRegex(item['next'], '[A-Za-z]')
            self.assertNotRegex(item['next'], r'(?:^|\s)/\S+')
            key = item['side'], item['check']
            if item['check'] in REQUIRED[item['side']]:
                self.assertNotIn(key, items)
            items[key] = item
        for side, checks in REQUIRED.items():
            for check in checks:
                self.assertIn((side, check), items)
        self.assertEqual(items['origin', 'component_version']['status'], 'pass')
        self.assertEqual(items['adapter', 'readback_capacity']['status'], 'unverified')
        if '--machine' in args:
            for check in ('component_version', 'pairing_config'):
                self.assertEqual(items['executor', check]['status'], 'unverified')
        return items

    def pairings(self, v1, v2):
        for path, present, cfg in ((self.v1, v1, self.f.o_pairings_cfg),
                                   (self.v2, v2, self.config)):
            if present:
                self.f.write_json_600(path, cfg)
            else:
                path.unlink(missing_ok=True)

    def test_status_pairings_and_original_communication(self):
        args = ['status', RP.R_PANE, '--show-trust', *REMOTE]
        for v1, v2 in MATRIX:
            with self.subTest(v1=v1, v2=v2):
                self.pairings(v1, v2)
                obj = self.payload(args)
                self.assertEqual(set(obj.get('communication', {})), COMM_KEYS)
                self.assertEqual(obj['communication'], QUESTION[v1])
                state = CONFIGURED if v2 else MISSING
                self.pull_state(obj, state)
                lines = [line for line in self.cli([*args, '--text']).splitlines()
                         if line.startswith('task_pull:')]
                self.assertEqual(len(lines), 1)
                self.assertRegex(lines[0], r'^task_pull: ' + state +
                                 r' \([a-z][a-z0-9_]{1,31}\) end_to_end=unverified\Z')

    def test_visibility_matrix(self):
        args = ['status', RP.R_PANE, *REMOTE]
        for v1, v2 in MATRIX:
            with self.subTest(v1=v1, v2=v2):
                self.pairings(v1, v2)
                self.assertNotIn('task_pull', self.payload(args))
                env = {'HERDR_PANE_ID': RP.O_LOW}
                hidden = self.payload([*args, '--show-trust'], env=env)
                self.assertNotIn('communication', hidden)
                self.assertNotIn('task_pull', hidden)
                self.assertNotIn('task_pull:', self.cli([*args, '--show-trust', '--text'], env=env))

        # A trusted label can retain caller-only communication when the target
        # binding is hidden. Follow communication, not the binding key.
        self.f.write_json_600(self.domain / self.led.TRUST_REVOKED_NAME,
                              {'version': 1, 'revoked': [RP.O_CALLER_GRANT]})
        caller_only = self.payload([*args, '--show-trust'])
        self.assertNotIn('binding', caller_only)
        self.assertIn('communication', caller_only)
        self.pull_state(caller_only, CONFIGURED)

    def test_doctor_pairings_matrix(self):
        for v1, v2 in MATRIX:
            with self.subTest(v1=v1, v2=v2):
                self.pairings(v1, v2)
                items = self.doctor(CONFIGURED if v2 else MISSING, REMOTE + TARGET)
                self.assertEqual(items['origin', 'trust_binding']['status'], 'pass')
                pairing = items['origin', 'pairing_config']
                self.assertEqual(pairing['status'], 'pass' if v2 else 'fail')
                if not v2:
                    self.assertEqual(pairing['reason'], MISSING)
                self.assertEqual(items['origin', 'question_pairing_config']['status'],
                                 'pass' if v1 else 'unverified')
                self.assertEqual(items['adapter', 'adapter_pane']['status'],
                                 'pass' if v2 else 'unverified')
                if v2:
                    self.assertEqual(items['executor', 'trust_binding']['status'], 'pass')
                    self.assertEqual(items['adapter', 'readback_source']['status'], 'pass')

    def test_question_pairing_does_not_authorize_tasks(self):
        self.pairings(True, False)
        before = self.f.o_task_files()
        self.cli(['ask', RP.R_PANE, CARD, '--task', *REMOTE, '--json'], rc=11, readonly=False)
        self.assertEqual(self.f.o_task_files(), before)
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertEqual(self.f.r_files(), [])

    def invalid_configs(self):
        original_lstat = os.lstat
        manifest = self.domain / '.domain'
        saved_manifest = manifest.read_bytes()
        for case in ('mode', 'json', 'command', 'link', 'key', 'version', 'manifest', 'owner'):
            with self.subTest(case=case), ExitStack() as stack:
                cfg = json.loads(json.dumps(self.config))
                if case == 'command':
                    cfg['remotes'][RP.M]['command'] = [self.marker]
                elif case == 'key':
                    cfg['remotes'][RP.M]['key'] = self.marker
                elif case == 'version':
                    cfg['version'] = 1
                self.v2.unlink(missing_ok=True)
                self.f.write_json_600(self.v2, cfg)
                if case == 'mode':
                    self.v2.chmod(0o644)
                elif case == 'json':
                    self.v2.write_text('{' + self.marker)
                elif case == 'link':
                    target = self.v2.with_suffix('.copy')
                    self.v2.rename(target)
                    self.v2.symlink_to(target)
                elif case == 'manifest':
                    manifest.write_text('{' + self.marker)
                    stack.callback(manifest.write_bytes, saved_manifest)
                elif case == 'owner':
                    def wrong_uid(path, *args, **kwargs):
                        st = original_lstat(path, *args, **kwargs)
                        if path == str(self.v2):
                            return os.stat_result((*st[:4], st.st_uid + 1, *st[5:]))
                        return st
                    stack.enter_context(mock.patch.object(os, 'lstat', wrong_uid))
                yield case

    def test_invalid_task_config_status(self):
        for case in self.invalid_configs():
            with self.subTest(status=case):
                obj = self.payload(['status', RP.R_PANE, '--show-trust', *REMOTE])
                self.assertIn('communication', obj)
                self.pull_state(obj, 'invalid')

    def test_invalid_task_config_doctor(self):
        for case in self.invalid_configs():
            with self.subTest(doctor=case):
                items = self.doctor('invalid', REMOTE + TARGET)
                pair = items['origin', 'pairing_config']
                self.assertEqual((pair['status'], pair['reason']), ('fail', 'config_invalid'))
                self.assertEqual(items['adapter', 'adapter_pane']['status'], 'unverified')

    def test_status_scope_and_machine_alias(self):
        args = ['status', RP.R_PANE, '--show-trust', '--machine', RP.M_LABEL]
        self.pull_state(self.payload(args), CONFIGURED)
        remotes = self.config['remotes']
        remotes['different-id'] = remotes.pop(RP.M)
        self.f.write_json_600(self.v2, self.config)
        for selector in (RP.M, RP.M_LABEL):
            with self.subTest(selector=selector):
                obj = self.payload([*args[:-1], selector])
                self.assertEqual(self.pull_state(obj, MISSING)['reason'], 'target_not_paired')
                self.assertEqual(obj.get('communication'), QUESTION[True])
        self.pull_state(self.payload(['status', RP.O_PANE, '--show-trust']), CONFIGURED)
        self.doctor(MISSING, REMOTE + TARGET)

    def test_no_trust_or_task_directory(self):
        env = {'HAO_TRUST_DIR': str(self.root / 'absent-domain'),
               'HAO_STATE_DIR': str(self.root / 'absent-ledger'), 'HERDR_PANE_ID': None}
        items = self.doctor(MISSING, env=env)
        self.assertEqual(items['origin', 'pairing_config']['reason'], MISSING)
        self.assertEqual(items['origin', 'trust_binding']['status'], 'unverified')
        self.pull_state(self.payload(['status', RP.O_PANE, '--show-trust'], env=env), MISSING)

    def test_local_executor(self):
        obj = self.payload(['status', RP.R_PANE, '--show-trust'], side='r')
        self.pull_state(obj, CONFIGURED)
        items = self.doctor(CONFIGURED, side='r')
        self.assertEqual(items['executor', 'pairing_config']['status'], 'pass')
        self.assertEqual(items['origin', 'question_pairing_config']['status'], 'pass')

    def test_empty_and_malformed_question_pairing(self):
        for case, status in [('empty', 'unverified'), ('invalid', 'fail')]:
            with self.subTest(case=case):
                if case == 'empty':
                    self.f.write_json_600(self.v1, dict(self.f.o_pairings_cfg, remotes={}))
                else:
                    self.v1.write_text('{' + self.marker)
                items = self.doctor(CONFIGURED, REMOTE)
                self.assertEqual(items['origin', 'question_pairing_config']['status'], status)
                self.assertEqual(items['origin', 'pairing_config']['status'], 'pass')

    def test_caller_and_target_binding(self):
        revoked = self.domain / self.led.TRUST_REVOKED_NAME
        for grant, side in ((RP.O_CALLER_GRANT, 'origin'), (RP.O_TARGET_GRANT, 'executor')):
            with self.subTest(side=side):
                self.f.write_json_600(revoked, {'version': 1, 'revoked': [grant]})
                items = self.doctor(CONFIGURED, REMOTE + TARGET)
                self.assertEqual(items[side, 'trust_binding']['status'], 'fail')
        revoked.unlink()
        with self.subTest(no_caller=True):
            items = self.doctor(CONFIGURED, REMOTE, env={'HERDR_PANE_ID': None})
            self.assertEqual(items['origin', 'trust_binding']['status'], 'unverified')
            missing = items['executor', 'trust_binding']
            self.assertEqual(missing['status'], 'unverified')
            self.assertRegex(missing['next'].lower(), r'--target|executor')

    def test_target_metadata(self):
        world = self.f.o_world
        pane = world['panes'][RP.M][RP.R_PANE]
        agent = world['agents'][RP.M][RP.R_PANE]
        for field, changes in [('label', {'label': 'hao-raven-analyst'}),
                               ('session', {'agent_session': dict(pane['agent_session'],
                                                                value=self.marker)}),
                               ('name', {'name': 'other'})]:
            with self.subTest(field=field), mock.patch.dict(
                    agent if field == 'name' else pane, changes):
                items = self.doctor(CONFIGURED, REMOTE + TARGET)
                self.assertEqual(items['executor', 'trust_binding']['status'], 'fail')
        with self.subTest(low=True):
            items = self.doctor(CONFIGURED, REMOTE + ['--target', RP.R_LOW])
            self.assertEqual(items['executor', 'trust_binding']['status'], 'fail')
        with self.subTest(read_failed=True):
            self.unreadable = RP.R_PANE
            items = self.doctor(CONFIGURED, REMOTE + TARGET)
            self.assertEqual(items['executor', 'trust_binding']['status'], 'unverified')

    def test_adapter_identity_and_separation(self):
        pane = self.f.o_world['panes'][RP.M][ADAPTER]
        for key, value in [('pane_id', RP.R_PANE), ('terminal_id', self.marker),
                           ('label', self.marker), ('agent', self.marker),
                           ('agent_session', {'value': self.marker})]:
            with self.subTest(key=key), mock.patch.dict(pane, {key: value}):
                items = self.doctor(CONFIGURED, REMOTE + TARGET)
                self.assertEqual(items['adapter', 'adapter_pane']['status'], 'fail')
        with self.subTest(same_pane=True):
            items = self.doctor(CONFIGURED, REMOTE + ['--target', ADAPTER])
            self.assertEqual(items['adapter', 'adapter_pane']['status'], 'fail')
        with self.subTest(read_failed=True):
            self.unreadable = ADAPTER
            items = self.doctor(CONFIGURED, REMOTE + TARGET)
            self.assertEqual(items['adapter', 'adapter_pane']['status'], 'unverified')

    def test_unreachable_machine_is_not_a_local_pairing_failure(self):
        self.offline = True
        items = self.doctor(CONFIGURED, REMOTE + TARGET)
        self.assertEqual(items['origin', 'pairing_config']['status'], 'pass')
        self.assertEqual(items['executor', 'trust_binding']['status'], 'unverified')
        self.assertEqual(items['adapter', 'adapter_pane']['status'], 'unverified')

    def test_readback_probes_never_prove_retention(self):
        for reply, expected in [(self.help, 'pass'), ((0, 'visible only', ''), 'fail'),
                                ((8, '', self.marker), 'unverified')]:
            with self.subTest(source=expected):
                self.help = reply
                self.no_layout = True
                items = self.doctor(CONFIGURED, REMOTE + TARGET)
                self.assertEqual(items['adapter', 'readback_source']['status'], expected)
                self.assertIn((RP.M, ('pane', 'layout', '--pane', ADAPTER)), self.calls)
                self.assertIn(('pane', 'read', '--help'), [args for _, args in self.calls])

    def test_doctor_parser(self):
        parser = HAO.build_parser()
        doctor = next(a.choices['doctor'] for a in parser._actions
                      if isinstance(a, argparse._SubParsersAction))
        self.assertLessEqual(len(doctor.format_help().splitlines()), 40)
        flags = doctor._option_string_actions
        for flag in ('--task-pull', '--target'):
            self.assertIn(flag, flags)
            self.assertTrue(flags[flag].help)
        self.assertIsInstance(flags['--task-pull'], argparse._StoreTrueAction)
        self.assertIsNone(flags['--target'].nargs)
        self.assertTrue(flags['--target'].metavar)
        self.assertFalse(parser.parse_args(['doctor']).task_pull)
        args = parser.parse_args(['doctor', '--task-pull', *REMOTE, *TARGET])
        self.assertTrue(args.task_pull)
        self.assertEqual(args.target, RP.R_PANE)

    def test_doctor_text(self):
        items = self.doctor(CONFIGURED, REMOTE + TARGET)
        lines = self.cli(['doctor', '--task-pull', *REMOTE, *TARGET]).splitlines()
        for (side, check), item in items.items():
            self.assertTrue(any(all(word in line for word in
                                    (side, check, item['status'], item['reason']))
                                for line in lines), (side, check))

    def test_legacy_doctor_bytes(self):
        out = self.cli(['doctor', *REMOTE, '--json'], readonly=False)
        self.assertEqual(out, '{"ok": true, "checks": [{"name": "machine", "ok": true}, '
                         '{"name": "ledger", "ok": true, "removed": 0, "kept": 0}], '
                         '"remote_machines": ["lab"]}\n')

    def test_executor_remote_diagnostics_rejected_before_resolution(self):
        for args in (['doctor', '--task-pull', *REMOTE],
                     ['status', RP.R_PANE, '--show-trust', *REMOTE]):
            for extra in ([], ['--json']):
                with self.subTest(command=args[0], json=bool(extra)), \
                        mock.patch.object(HAO, '_resolve_canonical_machine_context',
                                          wraps=HAO._resolve_canonical_machine_context) as rm, \
                        mock.patch.object(self, 'private', (*self.private, RP.M, RP.R_PANE)):
                    out = self.cli([*args, *extra], side='r', rc=11)
                    self.assertIn('E_ROUTE_DENIED', out)
                    rm.assert_not_called()
                    self.assertEqual(self.calls, [])

    def test_executor_direct_doctor_and_report_stay_local(self):
        env = {k: v for k, v in self.f.side_env('r').items() if v is not None}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(HAO, 'run_herdr', return_value=(8, '', '')) as backend, \
                mock.patch.object(HAO, 'pane_width', return_value=None) as width, \
                mock.patch.object(HAO, '_doctor_read_source_check',
                                  return_value='unverified') as source:
            self.assertEqual(HAO._doctor_task_pull_config_state()[0], 'executor')
            with self.subTest(entry='cmd_doctor'), \
                    mock.patch.object(HAO, '_doctor_task_pull_report') as report, \
                    mock.patch.object(HAO, '_policy_fail', wraps=HAO._policy_fail) as deny, \
                    mock.patch('sys.stdout'):
                rc = HAO.cmd_doctor(RP.M, task_pull=True)
                self.assertEqual(rc, 11)
                deny.assert_called_once_with('E_ROUTE_DENIED')
                report.assert_not_called()
                backend.assert_not_called()
            with self.subTest(entry='report'):
                HAO._doctor_task_pull_report(machine=RP.M, target=RP.R_PANE)
                for probe, index in ((backend, 1), (width, 1), (source, 0)):
                    for call in probe.call_args_list:
                        machine = (call.args[index] if len(call.args) > index
                                   else call.kwargs.get('machine'))
                        self.assertIsNone(machine)

    def _executor_items(self, args=(), env=None):
        with mock.patch.object(self.led, 'load_trust_bindings',
                               wraps=self.led.load_trust_bindings) as bindings, \
                mock.patch.object(HAO, 'pane_width', wraps=HAO.pane_width) as widths:
            items = self.doctor(CONFIGURED, args, side='r', env=env)
        bindings.assert_not_called()
        self.assertFalse([c for c in self.calls if c[0] is not None], self.calls)
        for call in widths.call_args_list:
            self.assertIsNone(call.args[1] if len(call.args) > 1 else call.kwargs.get('machine'))
        self.assertEqual(len(items), 10)
        for item in items.values():
            self.assertNotIn(item['reason'], ('caller_not_coordinator', 'target_binding_missing'))
            self.assertNotRegex(item['next'].lower(), r'grant|authoriz|authoris')
        return items

    def _check_item(self, items, side, check, status, reason, advice):
        self.assertEqual(items[side, check], {
            'side': side, 'check': check, 'status': status, 'reason': reason, 'next': advice})

    def test_executor_local_status_and_role_report(self):
        with mock.patch.object(HAO, 'pane_width', wraps=HAO.pane_width) as widths:
            out = self.cli(['status', RP.R_PANE, '--show-trust', '--text'], side='r')
        self.assertIn('task_pull: configured_unverified', out)
        self.assertFalse([c for c in self.calls if c[0] is not None], self.calls)
        for call in widths.call_args_list:
            self.assertIsNone(call.args[1] if len(call.args) > 1 else call.kwargs.get('machine'))
        text = self.cli(['doctor', '--task-pull'], side='r')
        self.assertFalse([c for c in self.calls if c[0] is not None], self.calls)
        self.assertNotRegex(text, r'caller_not_coordinator|target_binding_missing')
        self.assertNotRegex(text.lower(), r'grant|authoriz|authoris')
        items = self._executor_items()
        self.assertIn((None, ('pane', 'read', '--help')), self.calls)
        check = self._check_item
        check(items, 'origin', 'trust_binding', 'unverified', 'origin_side_check_required',
              'Run hao doctor --task-pull on the origin host to verify origin trust.')
        check(items, 'origin', 'pairing_config', 'unverified', 'origin_pairing_on_origin_host',
              'Run hao doctor --task-pull on the origin host to verify origin pairing.')
        check(items, 'origin', 'question_pairing_config', 'pass', 'question_pairing_configured',
              'No action needed.')
        for side in ('origin', 'executor'):
            check(items, side, 'component_version', 'pass', 'versions_meet_minimum',
                  'No action needed.')
        check(items, 'executor', 'trust_binding', 'pass', 'local_target_allowed',
              'No action needed.')
        check(items, 'executor', 'pairing_config', 'pass', 'executor_config_valid',
              'No action needed.')
        check(items, 'adapter', 'adapter_pane', 'unverified', 'adapter_unconfigured',
              'Configure a paired origin-side adapter pane before dispatching tasks.')
        check(items, 'adapter', 'readback_source', 'pass', 'readback_source_available',
              'No action needed.')
        check(items, 'adapter', 'readback_capacity', 'unverified', 'scrollback_retention_unproven',
              'Verify full-length synthetic frames in the real adapter pane before relying on readback.')

        question = Path(self.f.r_domain) / 'receipt-pairings.json'
        question.unlink()
        for case, status, reason in (('absent', 'unverified', 'no_question_pairing'),
                                     ('empty', 'unverified', 'no_question_pairing'),
                                     ('corrupt', 'fail', 'question_pairing_invalid')):
            with self.subTest(question=case):
                if case == 'empty':
                    self.f.write_json_600(question, dict(self.f.r_pairings_cfg, origins={}))
                elif case == 'corrupt':
                    question.write_text('{' + self.marker)
                item = self._executor_items()['origin', 'question_pairing_config']
                self.assertEqual((item['status'], item['reason']), (status, reason))

    def test_executor_local_target_allowlist(self):
        allowed = ('pass', 'local_target_allowed', 'No action needed.')
        denied = ('fail', 'target_not_allowed',
                  'Check allowed target panes in local pull origins config, then rerun.')
        missing = ('unverified', 'target_pane_required',
                   'Provide --target with an allowed local executor pane or set HERDR_PANE_ID.')
        for args, caller, expected in (([], RP.R_PANE, allowed), (TARGET, ADAPTER, allowed),
                                       (['--target', ADAPTER], RP.R_PANE, denied),
                                       ([], None, missing)):
            with self.subTest(args=args, caller=caller):
                items = self._executor_items(args, {'HERDR_PANE_ID': caller})
                self._check_item(items, 'executor', 'trust_binding', *expected)
                gets = [a for _, a in self.calls if a[:2] in (('pane', 'get'), ('agent', 'get'))]
                self.assertEqual(gets, [('pane', 'get', RP.R_PANE)] if expected == allowed else [])

        path = Path(self.f.r_domain) / 'herdr-pull.json'
        cfg = json.loads(path.read_bytes())
        entry = cfg['origins'][RP.O_PEER]
        cfg['origins']['another-origin'] = dict(entry, key=secrets.token_hex(32))
        entry['targets'] = [RP.R_LOW]
        self.f.write_json_600(path, cfg)
        self._check_item(self._executor_items(), 'executor', 'trust_binding', *allowed)

    def test_executor_local_pane_read_unavailable(self):
        for rc, raw in ((8, ''), (0, '{'), (0, '{}'),
                        (0, json.dumps({'result': {'pane': {'pane_id': ADAPTER}}}))):
            with self.subTest(rc=rc, raw=raw), \
                    mock.patch.object(self, 'original', return_value=(rc, raw, self.marker)):
                items = self._executor_items(TARGET)
                self._check_item(items, 'executor', 'trust_binding', 'unverified',
                                 'herdr_target_read_unavailable',
                                 'Check local Herdr pane metadata with read-only pane get, then retry.')

    def _check_versions(self, python, herdr, expected, *, stderr=False, rc=0, raises=False):
        commands = {('python3', '--version'): python, ('herdr', '--version'): herdr}

        def run(argv, **kwargs):
            if tuple(argv) not in commands:
                raise AssertionError(argv)
            if raises and argv[0] == 'herdr':
                raise OSError(self.marker)
            version = commands[tuple(argv)]
            return mock.Mock(returncode=rc if argv[0] == 'herdr' else 0,
                             stdout='' if stderr else version, stderr=version if stderr else '')

        for side, args in (('o', REMOTE + TARGET), ('r', [])):
            with self.subTest(side=side, python=python, herdr=herdr, stderr=stderr,
                              rc=rc, raises=raises), \
                    mock.patch.object(HAO.subprocess, 'run', side_effect=run) as sub:
                obj = self.payload(['doctor', '--task-pull', *args], side=side)
                self.assertCountEqual(sub.call_args_list, [
                    mock.call(list(cmd), capture_output=True, text=True, timeout=5)
                    for cmd in commands])
                self.assertIs(obj.get('ok'), True)
                self.pull_state(obj, CONFIGURED, doctor=True)
                self.assertIsInstance(obj.get('items'), list)
                components = [i for i in obj['items'] if i.get('check') == 'component_version']
                self.assertCountEqual([i['side'] for i in components], ['origin', 'executor'])
                items = {(i['side'], i['check']): i for i in components}
                self._check_item(items, 'origin', 'component_version', *expected)
                if side == 'r':
                    self.assertFalse([c for c in self.calls if c[0] is not None], self.calls)
                    self._check_item(items, 'executor', 'component_version', *expected)
                else:
                    self._check_item(items, 'executor', 'component_version', 'unverified',
                                     'remote_version_requires_local_check',
                                     'Run hao doctor --task-pull on the executor host to check its local components.')

    def test_versions_meet_minimum(self):
        ok = ('pass', 'versions_meet_minimum', 'No action needed.')
        self._check_versions('Python 3.9.0', 'herdr 0.9.5', ok)
        self._check_versions('Python 3.11.0', 'herdr 0.9.10', ok)
        self._check_versions('Python 3.9', 'herdr 0.9.5', ok, stderr=True)

    def test_versions_below_minimum(self):
        low = ('fail', 'version_below_minimum',
               'Upgrade to python3>=3.9 and herdr>=0.9.5, then rerun.')
        self._check_versions('Python 3.11.0', 'herdr 0.9.4', low)
        self._check_versions('Python 3.11.0', 'herdr 0.8.9', low)
        self._check_versions('Python 3.8.19', 'herdr 0.9.5', low)
        self._check_versions('Python 3.9', 'herdr 0.9 (also 0.9.10)', low)

    def test_version_format_command_and_interface_failures(self):
        unknown = ('unverified', 'version_format_unrecognized',
                   'Check python3>=3.9 and herdr>=0.9.5 versions manually, then rerun.')
        failed = ('unverified', 'version_check_unverified',
                  'Verify python3 and herdr version commands run successfully, then rerun.')
        self._check_versions('ok\n', 'herdr 0.9.5', unknown)
        self._check_versions('Python 3.9', 'ok\n', unknown)
        self._check_versions('Python 3.11.0', 'herdr 0.9.5', failed, rc=1)
        self._check_versions('Python 3.11.0', 'herdr 0.9.5', failed, raises=True)
        with mock.patch.object(HAO, '_doctor_pull_interface_ok', return_value=False):
            self._check_versions('Python 3.11.0', 'herdr 0.9.5', (
                'fail', 'pull_interface_missing',
                'Restore the pull interface functions exchange, stage, and main, then rerun.'))

    def _selector_list_calls(self):
        return [(machine, args[:2]) for machine, args in self.calls
                if args[:2] in (('pane', 'list'), ('agent', 'list'))]

    def _selector_issue(self, items, reason='target_selector_not_resolved'):
        self._check_item(items, 'executor', 'trust_binding', 'unverified', reason,
                         'Pass the explicit target pane ID to --target for this target check.')

    def test_origin_target_name_and_label_match_pane_id(self):
        obj = self.payload(['doctor', '--task-pull', *REMOTE, *TARGET])
        self.assertEqual(self._selector_list_calls(), [])
        baseline, = [item for item in obj['items'] if
                     (item['side'], item['check']) == ('executor', 'trust_binding')]
        self.assertEqual((baseline['status'], baseline['reason']), ('pass', 'target_binding_active'))
        agents = self.f.o_world['agents'][RP.M]
        label = self.f.o_world['panes'][RP.M][RP.R_PANE]['label']
        for selector in (agents[RP.R_PANE]['name'], label):
            with self.subTest(selector=selector), \
                    mock.patch.object(self, 'private', (*self.private, selector)):
                items = self.doctor(CONFIGURED, [*REMOTE, '--target', selector])
                self.assertEqual(items['executor', 'trust_binding'], baseline)
                self.assertEqual(items['origin', 'trust_binding']['status'], 'pass')
                self.assertEqual(items['adapter', 'adapter_pane']['status'], 'pass')
                self.assertCountEqual(self._selector_list_calls(),
                                      [(RP.M, ('pane', 'list')), (RP.M, ('agent', 'list'))])
        # Isolation must compare the resolved ID even when the input is a name.
        alias = 'helper-alias'
        with self.subTest(selector=alias), mock.patch.dict(
                agents, {ADAPTER: dict(agents[RP.R_PANE], name=alias, pane_id=ADAPTER)}), \
                mock.patch.object(self, 'private', (*self.private, alias)):
            items = self.doctor(CONFIGURED, [*REMOTE, '--target', alias])
            self.assertEqual(items['adapter', 'adapter_pane']['status'], 'fail')

    def test_origin_selector_errors_distinct_from_unreachable_target(self):
        agents = self.f.o_world['agents'][RP.M]
        name = agents[RP.R_PANE]['name']
        duplicates = {pane: dict(agents[pane], name='raven-dup', pane_id=pane)
                      for pane in (RP.R_PANE, RP.R_LOW)}
        for selector in ('missing-agent-xyz', 'raven-dup', 'claude', name):
            offline = selector == name
            with self.subTest(selector=selector), \
                    mock.patch.dict(agents, duplicates if selector == 'raven-dup' else {}), \
                    mock.patch.object(self, 'private', (*self.private, selector, RP.R_LOW)), \
                    mock.patch.object(self, 'offline', offline):
                items = self.doctor(CONFIGURED, [*REMOTE, '--target', selector])
                self._selector_issue(items, 'target_resolution_unavailable' if offline
                                     else 'target_selector_not_resolved')
                for kind in ('pane', 'agent'):
                    self.assertFalse(any(args[:3] == (kind, 'get', selector)
                                         for _, args in self.calls))
        with self.subTest(unreachable=True), mock.patch.object(self, 'unreadable', RP.R_PANE), \
                mock.patch.object(self, 'private', (*self.private, name)):
            items = self.doctor(CONFIGURED, [*REMOTE, '--target', name])
            self.assertIn((RP.M, ('pane', 'get', RP.R_PANE)), self.calls)
            item = items['executor', 'trust_binding']
            self.assertEqual((item['status'], item['reason']),
                             ('unverified', 'herdr_target_read_unavailable'))

    def test_executor_resolves_local_selectors_before_allowlist(self):
        panes = self.f.r_world['panes']['local']
        name = self.f.r_world['agents']['local'][RP.R_PANE]['name']
        for selector in (name, panes[RP.R_PANE]['label']):
            with self.subTest(selector=selector), \
                    mock.patch.object(self, 'private', (*self.private, selector)):
                items = self._executor_items(['--target', selector])
                self._check_item(items, 'executor', 'trust_binding', 'pass',
                                 'local_target_allowed', 'No action needed.')
                self.assertIn((None, ('pane', 'get', RP.R_PANE)), self.calls)
                self.assertTrue(self._selector_list_calls())
        missing = 'missing-local-xyz'
        with self.subTest(selector=missing), mock.patch.object(self, 'private', (*self.private, missing)):
            self._selector_issue(self._executor_items(['--target', missing]))
            self.assertFalse([a for _, a in self.calls if a[:2] in (('pane', 'get'), ('agent', 'get'))])
        # R's fixture only seeds the allowed pane locally. Expose its other pane for this check.
        low = self.f.o_world['panes'][RP.M][RP.R_LOW]
        with mock.patch.dict(panes, {RP.R_LOW: low}):
            label = panes[RP.R_LOW]['label']
            self.assertNotEqual(label, panes[RP.R_PANE]['label'])
            cfg = json.loads((Path(self.f.r_domain) / 'herdr-pull.json').read_bytes())
            self.assertFalse(any(RP.R_LOW in entry['targets'] for entry in cfg['origins'].values()))
            with mock.patch.object(self, 'private', (*self.private, label, RP.R_LOW)):
                direct = self._executor_items(['--target', RP.R_LOW])
                items = self._executor_items(['--target', label])
            self.assertTrue(self._selector_list_calls())
            self._check_item(items, 'executor', 'trust_binding', 'fail', 'target_not_allowed',
                             'Check allowed target panes in local pull origins config, then rerun.')
            self.assertEqual(items['executor', 'trust_binding'], direct['executor', 'trust_binding'])

    def test_target_selector_preserves_pull_summary(self):
        args = ['doctor', '--task-pull', *REMOTE]
        direct = self.payload([*args, *TARGET])
        summary = self.pull_state(direct, CONFIGURED, doctor=True)
        name = self.f.o_world['agents'][RP.M][RP.R_PANE]['name']
        with mock.patch.object(self, 'private', (*self.private, name)):
            named = self.payload([*args, '--target', name])
        self.assertEqual(self.pull_state(named, CONFIGURED, doctor=True), summary)

    def _check_executor_view(self, items, mode):
        self.assertEqual(len(items), 10)
        self._check_item(items, 'origin', 'trust_binding', 'unverified',
                         'origin_side_check_required',
                         'Run hao doctor --task-pull on the origin host to verify origin trust.')
        self._check_item(items, 'origin', 'pairing_config', 'unverified',
                         'origin_pairing_on_origin_host',
                         'Run hao doctor --task-pull on the origin host to verify origin pairing.')
        if mode == 'executor':
            self._check_item(items, 'executor', 'pairing_config', 'pass',
                             'executor_config_valid', 'No action needed.')
            self._check_item(items, 'executor', 'trust_binding', 'pass',
                             'local_target_allowed', 'No action needed.')
            return
        if mode == 'absent':
            self._check_item(items, 'executor', 'pairing_config', 'fail', 'not_configured',
                             'Configure local executor herdr-pull.json with executor_only true, then rerun.')
        else:
            self._check_item(items, 'executor', 'pairing_config', 'fail', 'config_invalid',
                             'Repair local herdr-pull.json to a valid executor_only configuration, then rerun.')
        self._check_item(items, 'executor', 'trust_binding', 'unverified',
                         'executor_pairing_required',
                         'Configure local executor herdr-pull.json before checking target allowlists.')

    def _check_local_probes(self, no_target=False):
        self.assertFalse([c for c in self.calls if c[0] is not None], self.calls)
        if no_target:
            self.assertFalse([a for _, a in self.calls if a[:2] in (('pane', 'get'), ('agent', 'get'))])

    def test_expected_executor_without_local_config(self):
        self.v2.unlink()
        try:
            args = ['--role', 'executor']
            with mock.patch.object(self.led, 'load_trust_bindings',
                                   wraps=self.led.load_trust_bindings) as bindings:
                items = self.doctor(MISSING, args)
                self._check_executor_view(items, 'absent')
                self._check_local_probes(no_target=True)
                text = self.cli(['doctor', '--task-pull', *args])
                self._check_local_probes(no_target=True)
                self.assertNotIn('caller_not_coordinator', text)
                self.assertIn('not_configured', text)
                missing = self.doctor(MISSING, args, env={'HERDR_PANE_ID': None})
                self._check_local_probes(no_target=True)
                self._check_item(missing, 'executor', 'trust_binding', 'unverified',
                                 'target_pane_required',
                                 'Provide --target with an allowed local executor pane or set HERDR_PANE_ID.')
                name = 'missing-local-xyz'
                with mock.patch.object(self, 'private', (*self.private, name)):
                    unresolved = self.doctor(MISSING, [*args, '--target', name])
                self._selector_issue(unresolved)
                self._check_local_probes(no_target=True)
                bindings.assert_not_called()
            default = self.doctor(MISSING)
            self._check_local_probes()
            self._check_item(default, 'origin', 'pairing_config', 'fail', 'not_configured',
                             'Configure the v2 task pull pairing file on the origin host.')
        finally:
            self.f.write_json_600(self.v2, self.config)

    def test_expected_executor_invalid_origin_and_valid_config(self):
        args = ['--role', 'executor']

        def check_conflict(mode):
            state = CONFIGURED if mode == 'origin' else 'invalid'
            with mock.patch.object(HAO, 'pane_width', wraps=HAO.pane_width) as widths, \
                    mock.patch.object(HAO, '_doctor_adapter_pane_item',
                                      wraps=HAO._doctor_adapter_pane_item) as select_pane, \
                    mock.patch.object(HAO, '_doctor_adapter_capacity_item',
                                      wraps=HAO._doctor_adapter_capacity_item) as select_capacity:
                items = self.doctor(state, args)
            self._check_executor_view(items, mode)
            self.assertEqual([c for c in self.calls if c[0] is not None], [])
            self._check_local_probes(no_target=True)
            widths.assert_not_called()
            self.assertIn((None, ('pane', 'read', '--help')), self.calls)
            self._check_item(items, 'adapter', 'adapter_pane', 'unverified',
                             'role_config_mismatch',
                             'Repair local herdr-pull.json to an executor_only configuration, then rerun.')
            self._check_item(items, 'adapter', 'readback_capacity', 'unverified',
                             'role_config_mismatch',
                             'Repair local herdr-pull.json first; scrollback retention is still unverified.')
            select_pane.assert_not_called()
            select_capacity.assert_not_called()

        with self.subTest(config='invalid'):
            try:
                self.v2.write_text('{bad', encoding='utf-8')
                self.v2.chmod(0o600)
                check_conflict('invalid')
            finally:
                self.f.write_json_600(self.v2, self.config)

        multi = json.loads(json.dumps(self.config))
        multi['remotes']['lab-second'] = dict(
            multi['remotes'][RP.M], key=secrets.token_hex(32), peer='target-r-second',
            adapter_pane='w9:p77', adapter_terminal_id='term-helper-2')
        for cfg in (self.config, multi):
            with self.subTest(config='origin', remotes=len(cfg['remotes'])):
                try:
                    self.f.write_json_600(self.v2, cfg)
                    check_conflict('origin')
                finally:
                    self.f.write_json_600(self.v2, self.config)
        with self.subTest(config='executor'):
            default = self._executor_items()
            explicit = self._executor_items(args)
            self.assertEqual(explicit, default)
            self._check_executor_view(explicit, 'executor')

    def test_expected_role_never_enables_executor_outbound_calls(self):
        for role in ('origin', 'executor'):
            args = ['doctor', '--task-pull', '--role', role]
            with self.subTest(role=role, remote=True):
                self.cli([*args, *REMOTE], side='r', rc=11)
                self.assertEqual(self.calls, [])
            with self.subTest(role=role, remote=False):
                data = self.payload(args, side='r')
                self._check_local_probes()
                self.assertIs(data.get('ok'), True)
                self.pull_state(data, CONFIGURED, doctor=True)
                self.assertEqual(len(data['items']), 10)
                items = {(i['side'], i['check']): i for i in data['items']}
                self.assertEqual(set(items), {(s, c) for s in REQUIRED for c in REQUIRED[s]})
                for item in items.values():
                    self.assertNotRegex(item['next'].lower(), r'grant|authoriz')
                if role == 'origin':
                    self._check_item(items, 'origin', 'pairing_config', 'fail', 'config_invalid',
                                     'Repair the local v2 task pull pairing configuration, then rerun.')
                else:
                    self._check_executor_view(items, 'executor')

    def test_expected_role_four_host_pairings(self):
        rpath = Path(self.f.r_domain) / 'herdr-pull.json'
        saved = {path: path.read_bytes() for path in (self.v2, rpath)}
        r_config = json.loads(saved[rpath])
        args = ['--role', 'executor']
        try:
            for origin, executor in MATRIX:
                with self.subTest(origin=origin, executor=executor):
                    for present, path, cfg in ((origin, self.v2, self.config),
                                               (executor, rpath, r_config)):
                        if present:
                            self.f.write_json_600(path, cfg)
                        else:
                            path.unlink(missing_ok=True)
                    state = CONFIGURED if origin else MISSING
                    local = self.doctor(state)
                    expected = (('pass', 'local_config_valid', 'No action needed.') if origin else
                                ('fail', 'not_configured',
                                 'Configure the v2 task pull pairing file on the origin host.'))
                    self._check_item(local, 'origin', 'pairing_config', *expected)
                    self._check_executor_view(self.doctor(state, args), 'origin' if origin else 'absent')
                    remote_args = ['doctor', '--task-pull', *REMOTE, *TARGET]
                    remote = self.payload(remote_args)
                    self.assertIs(remote.get('ok'), True)
                    self.pull_state(remote, state, doctor=True)
                    self.assertEqual(len(remote['items']), 10)
                    remote_items = {(i['side'], i['check']): i for i in remote['items']}
                    self._check_item(remote_items, 'origin', 'pairing_config', *expected)
                    selected = self.payload([*remote_args, *args])
                    self.assertEqual(selected, remote)
                    actual = self.doctor(CONFIGURED if executor else MISSING,
                                         [] if executor else args, side='r')
                    self._check_local_probes(no_target=not executor)
                    self._check_executor_view(actual, 'executor' if executor else 'absent')
        finally:
            for path, raw in saved.items():
                path.write_bytes(raw)
                path.chmod(0o600)

    def test_expected_role_parser_and_help(self):
        parser = HAO.build_parser()
        subs = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
        self.assertIsNotNone(subs)
        doctor = subs.choices['doctor']
        action = next((a for a in doctor._actions if '--role' in a.option_strings), None)
        self.assertIsNotNone(action)
        self.assertEqual(action.dest, 'role')
        self.assertIsNone(action.default)
        self.assertEqual(set(action.choices), {'origin', 'executor'})
        for option in doctor._actions:
            if option.dest != 'help':
                self.assertTrue(option.help)
        help_text = doctor.format_help()
        self.assertIn('--role', help_text)
        self.assertLessEqual(len(help_text.splitlines()), 40)
        self.cli(['doctor', '--task-pull', '--role', 'bogus'], rc=2)
        self.assertEqual(self.calls, [])
        plain = parser.parse_args(['doctor', '--role', 'origin'])
        self.assertIs(plain.task_pull, False)
        self.assertEqual(plain.role, 'origin')
        explicit = parser.parse_args(['doctor', '--task-pull', '--role', 'executor'])
        self.assertIs(explicit.task_pull, True)
        self.assertEqual(explicit.role, 'executor')


class TestSyntheticTemplate(unittest.TestCase):
    def test_card_documented_and_valid(self):
        tc = HAO._load_module('hao_taskcard', 'taskcard.py')
        self.assertEqual(tc.parse_task_spec(json.loads(CARD)).as_dict(), json.loads(CARD))
        self.assertIn(CARD, (Path(RP.SKILL_DIR) / 'references/remote.md').read_text(encoding='utf-8'))

    def test_result_documented_and_safe(self):
        boundary = HAO._boundary()
        self.assertEqual(boundary.sanitize_untrusted_reply(RESULT), RESULT)
        self.assertFalse(boundary.scan_root_secrets(RESULT))
        self.assertTrue(boundary.check_final_egress_payload(RESULT, ()))
        self.assertIn(RESULT, (Path(RP.SKILL_DIR) / 'references/remote.md').read_text(encoding='utf-8'))
