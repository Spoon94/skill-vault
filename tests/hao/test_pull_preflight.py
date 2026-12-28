"""Offline registration boundary tests for cross-machine task cards."""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

import test_origin_recovery as recovery
import test_remote_peer as RP
from test_task_pull import ADAPTER


class TestPullPreflight(unittest.TestCase):
    def setUp(self):
        self.origin = recovery.TestOriginRecovery('runTest')
        self.addCleanup(self.origin.doCleanups)
        self.origin.setUp()
        self.f = self.origin.f
        self.ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        self.runs = 0
        self.prompts = 0
        self.layout_fault = None
        self.lose_registration = False
        self.lose_layout_after_run = False
        original = self.f._fake

        def observe(side, args, machine=None):
            if side == 'o' and machine == RP.M:
                if (args == ['pane', 'layout', '--pane', ADAPTER]
                        and self.layout_fault is not None):
                    fault, self.layout_fault = self.layout_fault, None
                    if fault == 'io':
                        return 8, '', 'synthetic layout I/O failure'
                    pane = {'pane_id': ADAPTER, 'rect': {'width': 0}}
                    return 0, json.dumps({'result': {'layout': {'panes': [pane]}}}), ''
                if args[:2] == ['pane', 'run']:
                    self.runs += 1
                    reply = original(side, args, machine)
                    if self.lose_layout_after_run:
                        self.layout_fault = 'io'
                        self.lose_layout_after_run = False
                    if self.lose_registration:
                        self.lose_registration = False
                        return 8, '', 'lost registration response'
                    return reply
                if args[:2] == ['agent', 'prompt']:
                    self.prompts += 1
            return original(side, args, machine)

        transport = mock.patch.object(self.f, '_fake', side_effect=observe)
        transport.start()
        self.addCleanup(transport.stop)
        pull = RP.hao._load_module('hao_pull', 'pull.py')
        exchange = mock.patch.object(pull, 'exchange', wraps=pull.exchange)
        self.exchange = exchange.start()
        self.addCleanup(exchange.stop)

    def dispatch(self, env=None):
        return self.f.run_side('o', self.origin.args, env)

    def registrations(self):
        return sorted(p.stem for p in Path(self.f.r_receipts).glob('*.json'))

    def assert_transport(self, runs, prompts):
        self.assertEqual((self.runs, self.prompts), (runs, prompts))
        for call in self.exchange.call_args_list:
            op = call.args[2] if len(call.args) > 2 else call.kwargs['op']
            self.assertNotEqual(op, 'cancel')
        log = Path(self.f.o_log)
        self.assertEqual(len(log.read_text().splitlines()) if log.exists() else 0, prompts)

    def check_unsent(self, failed):
        rc, out, err = failed
        self.assertIn(rc, (8, 11), (out, err))
        self.assert_transport(0, 0)
        self.assertEqual(self.registrations(), [])
        old = [name[:-5] for name in self.f.o_task_files()]
        self.assertLessEqual(len(old), 1)
        for sid in old:
            self.assertIn(self.f.o_record(sid)['status'], ('cancelled', 'failed'))
            self.assertFalse(self.origin.locator(sid).exists())
        self.assertEqual(self.origin.occupancy(), [])
        locators = Path(self.f.o_domain) / 'receipt-origins'
        self.assertEqual(list(locators.glob('*.json')), [])
        self.assertNotIn('registration_unverified', out + err)
        self.assertNotIn('pending_verification', out + err)

        new = self.origin.ask()
        self.assertNotIn(new, old)
        self.assert_transport(1, 1)
        self.assertEqual(self.registrations(), [new])
        self.assertEqual(self.origin.remote_status(new), 'registered')
        self.assertEqual(self.origin.occupancy(), [new])
        self.assertTrue(self.origin.locator(new).is_file())

    def test_first_adapter_layout_io_failure(self):
        self.layout_fault = 'io'
        result = self.dispatch()
        self.assertIsNone(self.layout_fault)
        self.check_unsent(result)

    def test_first_adapter_width_zero(self):
        self.layout_fault = 'zero'
        result = self.dispatch()
        self.assertIsNone(self.layout_fault)
        self.check_unsent(result)

    def locator_failure(self, committed):
        write = self.ledger.write_origin_locator
        observed = []

        def interrupt(sid, ledger_dir, expires_at):
            if committed:
                write(sid, ledger_dir, expires_at)
            observed.append((sid, self.origin.locator(sid).is_file()))
            raise OSError('synthetic origin locator failure')

        with mock.patch.object(self.ledger, 'write_origin_locator', interrupt):
            result = self.dispatch()
        self.assertEqual(len(observed), 1)
        sid, existed = observed[0]
        self.assertEqual(existed, committed)
        return sid, result

    def test_locator_failure_before_write(self):
        sid, result = self.locator_failure(False)
        self.assertFalse(self.origin.locator(sid).exists())
        self.check_unsent(result)

    def test_locator_failure_after_commit(self):
        sid, result = self.locator_failure(True)
        self.assertFalse(self.origin.locator(sid).exists())
        self.check_unsent(result)

    def check_reserved(self, sid, result, runs):
        rc, out, err = result
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(json.loads(out).get('shortid'), sid)
        before = self.f.o_record(sid)
        self.assertEqual(before['status'], 'running')
        self.assertEqual(self.origin.occupancy(), [sid])
        self.assert_transport(runs, 0)
        other = Path(self.f.tmp.name) / 'other'
        for env in (None, {'HAO_STATE_DIR': str(other)}):
            self.assertEqual(self.dispatch(env)[0], 6)
            self.assertEqual(self.origin.occupancy(), [sid])
            self.assertEqual(self.f.o_record(sid), before)
            self.assert_transport(runs, 0)
        self.assertEqual(self.f.o_task_files(), [sid + '.json'])
        self.assertEqual(list(other.glob('*.json')), [])

    def test_uncommitted_local_failure_keeps_original_seat(self):
        replace = os.replace
        failures = []

        def fail_terminal_write(src, dst):
            path = Path(dst)
            if path.parent == Path(self.f.o_state) and path.suffix == '.json':
                record = json.loads(Path(src).read_bytes())
                if record.get('status') in ('cancelled', 'failed'):
                    failures.append(path.stem)
                    raise OSError('synthetic terminal write failure')
            return replace(src, dst)

        with mock.patch.object(os, 'replace', fail_terminal_write):
            sid, result = self.locator_failure(True)
        self.assertIn(sid, failures)
        self.check_reserved(sid, result, 0)
        self.assertTrue(self.origin.locator(sid).is_file())
        self.assertEqual(self.registrations(), [])

    def check_registration_unknown(self):
        result = self.dispatch()
        sid, = self.registrations()
        self.assertEqual(json.loads(result[1])['status'], 'registration_unverified')
        self.check_reserved(sid, result, 1)
        self.assertEqual(self.origin.remote_status(sid), 'registered')
        self.assertTrue(self.origin.locator(sid).is_file())

    def test_lost_registration_response_is_not_unsent(self):
        self.lose_registration = True
        self.check_registration_unknown()
        self.assertFalse(self.lose_registration)

    def test_layout_failure_after_pane_run_is_not_unsent(self):
        self.lose_layout_after_run = True
        self.check_registration_unknown()
        self.assertFalse(self.lose_layout_after_run)
        self.assertIsNone(self.layout_fault)

    def test_send_phase_layout_failure_before_pane_run(self):
        previous = self.f._fake
        layouts = []

        def fail_second(side, args, machine=None):
            if (side == 'o' and machine == RP.M
                    and args == ['pane', 'layout', '--pane', ADAPTER]):
                layouts.append(args)
                if len(layouts) == 2:
                    return 8, '', 'synthetic send preflight failure'
            return previous(side, args, machine)

        with mock.patch.object(self.f, '_fake', side_effect=fail_second):
            result = self.dispatch()
        self.assertEqual(len(layouts), 2)
        self.assertEqual(self.runs, 0)
        self.check_unsent(result)

    def test_local_exchange_auth_rejection_before_send(self):
        original_actor = RP.hao._caller_actor

        def reject_exchange(*args, **kwargs):
            if kwargs.get('strict') is True:
                return {'kind': 'untrusted', 'binding': 'none',
                        'pane': RP.O_PANE, 'label': None, 'grant_id': None}
            return original_actor(*args, **kwargs)

        with mock.patch.object(RP.hao, '_caller_actor',
                               side_effect=reject_exchange):
            result = self.dispatch()
        self.check_unsent(result)

    def test_remote_registration_rejection_releases_once(self):
        pane = self.f.r_world['panes']['local'][RP.R_PANE]
        saved = pane['label']
        try:
            pane['label'] = 'hao-raven-scout-#trusted'
            self.f.save_worlds()
            result = self.dispatch()
        finally:
            pane['label'] = saved
            self.f.save_worlds()
        rc, out, err = result
        self.assertEqual(rc, 11, (out, err))
        self.assert_transport(1, 0)
        self.assertEqual(self.registrations(), [])
        sid, = self.f.o_task_files()
        sid = sid[:-5]
        self.assertEqual(self.f.o_record(sid)['status'], 'cancelled')
        self.assertFalse(self.origin.locator(sid).exists())
        self.assertEqual(self.origin.occupancy(), [])
        self.assertNotIn('registration_unverified', out + err)
        self.assertNotIn('pending_verification', out + err)
        other = Path(self.f.tmp.name) / 'other'
        rc, out, err = self.dispatch({'HAO_STATE_DIR': str(other)})
        self.assertEqual(rc, 0, (out, err))
        new = json.loads(out)['shortid']
        self.assertNotEqual(new, sid)
        self.assert_transport(2, 1)
        self.assertEqual(self.registrations(), [new])
        self.assertEqual(self.origin.occupancy(), [new])
        self.assertTrue(self.origin.locator(new).is_file())
        self.assertTrue((other / (new + '.json')).is_file())

    def test_unsent_recovery_dispatches_once_across_state_directory(self):
        self.layout_fault = 'zero'
        result = self.dispatch()
        self.assertIsNone(self.layout_fault)
        rc, out, err = result
        self.assertIn(rc, (8, 11), (out, err))
        self.assert_transport(0, 0)
        self.assertEqual(self.registrations(), [])
        old = [name[:-5] for name in self.f.o_task_files()]
        self.assertLessEqual(len(old), 1)
        for sid in old:
            self.assertIn(self.f.o_record(sid)['status'], ('cancelled', 'failed'))
            self.assertFalse(self.origin.locator(sid).exists())
        self.assertEqual(self.origin.occupancy(), [])
        locators = Path(self.f.o_domain) / 'receipt-origins'
        self.assertEqual(list(locators.glob('*.json')), [])
        self.assertNotIn('registration_unverified', out + err)
        self.assertNotIn('pending_verification', out + err)
        other = Path(self.f.tmp.name) / 'other'
        rc, out, err = self.dispatch({'HAO_STATE_DIR': str(other)})
        self.assertEqual(rc, 0, (out, err))
        new = json.loads(out)['shortid']
        self.assertNotIn(new, old)
        self.assert_transport(1, 1)
        self.assertEqual(self.registrations(), [new])
        self.assertEqual(self.origin.occupancy(), [new])
        self.assertTrue(self.origin.locator(new).is_file())
        self.assertTrue((other / (new + '.json')).is_file())

    def test_locator_failure_recovers_across_state_directory(self):
        sid, result = self.locator_failure(True)
        self.assertFalse(self.origin.locator(sid).exists())
        rc, out, err = result
        self.assertIn(rc, (8, 11), (out, err))
        self.assert_transport(0, 0)
        self.assertEqual(self.registrations(), [])
        self.assertLessEqual(self.f.o_task_files(), [sid + '.json'])
        if self.f.o_task_files():
            self.assertIn(self.f.o_record(sid)['status'],
                          ('cancelled', 'failed'))
        self.assertEqual(self.origin.occupancy(), [])
        locators = Path(self.f.o_domain) / 'receipt-origins'
        self.assertEqual(list(locators.glob('*.json')), [])
        self.assertNotIn('registration_unverified', out + err)
        self.assertNotIn('pending_verification', out + err)
        other = Path(self.f.tmp.name) / 'other'
        rc, out, err = self.dispatch({'HAO_STATE_DIR': str(other)})
        self.assertEqual(rc, 0, (out, err))
        new = json.loads(out)['shortid']
        self.assertNotEqual(new, sid)
        self.assert_transport(1, 1)
        self.assertEqual(self.registrations(), [new])
        self.assertEqual(self.origin.occupancy(), [new])
        self.assertTrue(self.origin.locator(new).is_file())
        self.assertTrue((other / (new + '.json')).is_file())
