"""Regression checks for the origin lifecycle, using synthetic local fixture processes."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_remote_peer as RP
from test_pull_lifecycle import PullCase


class TestOriginRecovery(unittest.TestCase):
    def setUp(self):
        self.f = PullCase('runTest')
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.args = ['ask', RP.R_PANE, '{"objective":"Verify a sample"}', '--task', '--machine', RP.M, '--json']

    def ask(self, env=None):
        rc, out, err = self.f.run_side('o', self.args, env)
        self.assertEqual(rc, 0, (out, err))
        return json.loads(out)['shortid']

    def test_ready_releases_seat_before_claim(self):
        self.check_reuse(None)

    def test_ready_releases_seat_across_directories(self):
        self.check_reuse({'HAO_STATE_DIR': str(Path(self.f.tmp.name) / 'other')})

    def check_reuse(self, env):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'first')[0], 0)
        child = self.ask(env)
        self.assertNotEqual(child, sid)
        self.assertEqual(self.f.o_record(sid)['status'], 'done')
        self.assertEqual(self.f.r_done(child, 'second')[0], 0)
        for item, summary in [(sid, 'first'), (child, 'second')]:
            rc, out, err = self.f.o_wait(item)
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(json.loads(out)['summary'], summary)
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 2)

    def test_wait_rechecks_remote_generation_after_import(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'sample answer')[0], 0)
        with mock.patch.object(RP.hao, '_prepare_claim_review', return_value=(None, 8)):
            self.assertEqual(self.f.o_wait(sid)[0], 8)
        self.assertEqual(self.f.o_record(sid)['status'], 'done')
        self.f.r_world['processes'][RP.R_PANE] = RP._proc(RP.R_PANE, 5200, 'changed')
        self.f.save_worlds()
        rc, out, err = self.f.o_wait(sid)
        self.assertEqual(rc, 11, (rc, out, err))
        self.assertNotIn('sample answer', out + err)
        self.assertEqual(self.f.o_record(sid)['status'], 'done')
        self.assertEqual(json.loads(Path(self.f.r_registry_path(sid)).read_text())['status'], 'ready')

    def test_cancel_reconciles_remote_before_releasing_seat(self):
        sid = self.ask()
        rc, out, err = self.f.run_side('o', ['cancel', sid, '--json'])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(Path(self.f.r_registry_path(sid)).read_text())['status'], 'cancelled')
        self.assertNotEqual(self.f.r_done(sid, 'late result')[0], 0)
        self.assertNotEqual(self.ask(), sid)

    def test_cancel_cannot_discard_ready_delivery(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'ready response')[0], 0)
        self.assertEqual(self.f.run_side('o', ['cancel', sid, '--json'])[0], 6)
        self.assertEqual(self.f.o_wait(sid)[0], 0)

    def test_lost_ack_retries_without_second_claim(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'answer')[0], 0)
        with mock.patch.object(RP.hao, '_pull_ack', return_value=None):
            self.assertEqual(self.f.o_wait(sid)[0], 0)
        self.assertIn('pull_ack', self.f.o_record(sid))
        rc, out, err = self.f.o_wait(sid, extra_env={'HAO_STATE_DIR':str(Path(self.f.tmp.name)/'other')})
        self.assertEqual(rc, 3, (out, err))
        self.assertNotIn('answer', out + err)
        self.assertEqual(json.loads(Path(self.f.r_registry_path(sid)).read_text())['status'], 'acked')
        self.assertNotIn('pull_ack', self.f.o_record(sid))

    def interrupt_claim(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'sample answer')[0], 0)
        with mock.patch.object(RP.hao, '_prepare_claim_review', return_value=(None, 8)):
            self.assertEqual(self.f.o_wait(sid)[0], 8)
        self.assertEqual(self.f.o_record(sid)['status'], 'done')
        return sid

    def test_recovery_without_drift_claims_once(self):
        sid = self.interrupt_claim()
        rc, out, err = self.f.o_wait(sid)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)['summary'], 'sample answer')
        self.assertEqual(self.f.o_wait(sid)[0], 3)
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)

    def check_changed_import(self, **change):
        sid = self.interrupt_claim()
        rec = self.f.o_record(sid)
        self.f.write_json_600(self.f.o_record_path(sid), dict(rec, **change))
        rc, out, err = self.f.o_wait(sid)
        self.assertEqual(rc, 11, (out, err))
        self.assertNotIn('answer', out + err)
        self.assertEqual(self.f.o_record(sid)['status'], 'done')
        self.assertEqual(self.remote_status(sid), 'ready')

    def test_recovered_claim_requires_original_digest(self):
        self.check_changed_import(summary='different answer')

    def test_recovered_claim_requires_original_version(self):
        self.check_changed_import(reply_version=2)

    def test_recovered_claim_requires_original_ref(self):
        self.check_changed_import(receipt_ref='0' * 32)

    def remote_status(self, sid):
        return json.loads(Path(self.f.r_registry_path(sid)).read_bytes())['status']

    def test_adapter_drift_after_import_keeps_claim_open(self):
        sid = self.interrupt_claim()
        from test_task_pull import ADAPTER
        self.f.r_world['panes']['local'][ADAPTER]['terminal_id'] = 'replacement'
        self.f.save_worlds()
        rc, out, err = self.f.o_wait(sid)
        self.assertNotEqual(rc, 0)
        self.assertNotIn('sample answer', out + err)
        self.assertEqual(self.f.o_record(sid)['status'], 'done')
        self.assertEqual(self.remote_status(sid), 'ready')

    def test_lost_cancel_confirmation_keeps_reservation_until_retry(self):
        sid = self.ask()
        original = self.f._fake

        def drop_reply(which, args, machine=None):
            result = original(which, args, machine)
            if args[:2] == ['pane', 'run'] and self.remote_status(sid) == 'cancelled':
                return 8, '', 'lost'
            return result

        cancel = ['cancel', sid, '--json']
        with mock.patch.object(self.f, '_fake', side_effect=drop_reply):
            self.assertEqual(self.f.run_side('o', cancel)[0], 8)
        self.assertEqual(self.remote_status(sid),
                         'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'running')
        self.assertTrue((Path(self.f.o_domain) / 'receipt-origins' / (sid + '.json')).exists())
        self.assertEqual(self.f.run_side('o', self.args)[0], 6)
        self.assertEqual(self.f.run_side('o', cancel)[0], 0)
        self.assertNotEqual(self.ask(), sid)
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 2)

    def test_same_pane_coordinates_on_different_machines(self):
        with mock.patch.object(RP, 'R_PANE', RP.O_PANE):
            f = PullCase('runTest')
            f.setUp()
            self.addCleanup(f.tearDown)
            sid = f.dispatch('{"objective":"Verify a sample"}', ['--task'])['shortid']
            self.assertEqual(f.r_done(sid, 'sample')[0], 0)
            self.assertEqual(f.o_wait(sid)[0], 0)
            rc, out, err = f.run_side('o', ['review', sid, 'show', '--json'])
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(json.loads(out)['review_state'], 'pending_review')
            import io
            decision = {'checks': [{'id': 'A1', 'state': 'verified', 'evidence_ref': 'check'}]}
            with mock.patch('sys.stdin', io.StringIO(json.dumps(decision))):
                rc, out, err = f.run_side('o', ['review', sid, 'accept', '--json'])
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(json.loads(out)['review_state'], 'accepted')

    def test_other_directory_review_and_rework_use_original_ledger(self):
        import io
        sid = self.ask()
        env = {'HAO_STATE_DIR': tempfile.mkdtemp(dir=self.f.tmp.name)}
        self.assertEqual(self.f.r_done(sid, 'sample')[0], 0)
        self.assertEqual(self.f.o_wait(sid, extra_env=env)[0], 0)
        self.assertEqual(self.f.run_side('o', ['review', sid, 'show', '--json'], env)[0], 0)
        with mock.patch('sys.stdin', io.StringIO(self.rework_input())):
            rc, out, err = self.f.run_side('o', ['review', sid, 'rework', '--json'], env)
        self.assertEqual(rc, 0, (out, err))
        child = json.loads(out)['new_shortid']
        self.assertEqual(self.f.o_record(child)['parent_sid'], sid)
        self.assertFalse((Path(env['HAO_STATE_DIR']) / '.reviews').exists())

    @staticmethod
    def rework_input():
        return json.dumps({'checks': [{'id': 'A1', 'state': 'failed'}],
                           'reason': 'Supply details'})

    def test_rework_rejected_after_registration_compensates(self):
        import io
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'sample')[0], 0)
        self.assertEqual(self.f.o_wait(sid)[0], 0)
        self.f.r_world['processes'][RP.R_PANE] = RP._proc(RP.R_PANE, 5200, 'changed')
        self.f.save_worlds()
        with mock.patch('sys.stdin', io.StringIO(self.rework_input())):
            rc, out, err = self.f.run_side('o', ['review', sid, 'rework', '--json'])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(json.loads(out)['error'], 'rework_dispatch_failed')
        child, = [p[:-5] for p in self.f.o_task_files() if p != sid + '.json']
        self.assertEqual(self.f.o_record(child)['status'], 'cancelled')
        self.assertEqual(self.remote_status(child),
                         'cancelled')
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)
        rc, out, err = self.f.run_side('o', ['review', sid, 'show', '--json'])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)['latest_sid'], sid)
        self.assertNotEqual(self.ask(), sid)

    def test_unconfirmed_registration_cancel_retries_original_id(self):
        original = self.f._fake

        def drop_confirmation(which, args, machine=None):
            result = original(which, args, machine)
            if args[:2] == ['pane', 'run']:
                return 8, '', 'lost'
            return result

        with mock.patch.object(self.f, '_fake', side_effect=drop_confirmation):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(json.loads(out)['status'], 'registration_unverified')
        sid = json.loads(out)['shortid']
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertEqual(self.f.run_side('o', ['cancel', sid, '--json'])[0], 0)
        self.assertEqual(self.remote_status(sid),
                         'cancelled')
        self.assertNotEqual(self.ask(), sid)
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)

    def test_ready_redispatch_requires_live_target(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'old response')[0], 0)
        proc = self.f.r_world['processes'][RP.R_PANE]
        self.f.r_world['processes'][RP.R_PANE] = RP._proc(RP.R_PANE, 5200, 'changed')
        self.f.save_worlds()
        before = self.f.o_record(sid)
        rc, out, err = self.f.run_side('o', self.args)
        self.assertNotEqual(rc, 0)
        self.assertNotIn('old response', out + err)
        self.assertEqual(self.f.o_record(sid), before)
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)
        self.f.r_world['processes'][RP.R_PANE] = proc
        self.f.save_worlds()
        self.assertNotEqual(self.ask(), sid)
        self.assertEqual(self.f.o_record(sid)['status'], 'done')
        self.assertEqual(self.remote_status(sid), 'ready')
        self.assertEqual(self.f.run_side('o', ['review', sid, 'show', '--json'])[0], 3)
        self.assertEqual(self.f.o_wait(sid)[0], 0)

    def test_cross_directory_review_requires_safe_locator(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'sample')[0], 0)
        self.assertEqual(self.f.o_wait(sid)[0], 0)
        locator = Path(self.f.o_domain) / 'receipt-origins' / (sid + '.json')
        env = {'HAO_STATE_DIR': tempfile.mkdtemp(dir=self.f.tmp.name)}
        args = ['review', sid, 'show', '--json']
        locator.chmod(0o644)
        self.assertNotEqual(self.f.run_side('o', args, env)[0], 0)
        locator.chmod(0o600)
        self.assertEqual(self.f.run_side('o', args, dict(env, HERDR_PANE_ID=RP.O_LOW))[0], 11)
        self.assertEqual(self.f.run_side('o', args, env)[0], 0)

    def check_ready_cannot_be_discarded(self, action):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'completed work')[0], 0)
        args = (['abort', sid] if action == 'abort' else
                ['stop', RP.R_PANE, '--waits', '--machine', RP.M])
        rc, out, err = self.f.run_side('o', args + ['--json'])
        self.assertNotEqual(rc, 0, (out, err))
        self.assertNotIn('completed work', out + err)
        self.assertEqual(self.remote_status(sid), 'ready')
        rc, out, err = self.f.o_wait(sid)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)['summary'], 'completed work')

    def test_abort_preserves_ready_delivery(self):
        self.check_ready_cannot_be_discarded('abort')

    def test_stop_waits_preserves_ready_delivery(self):
        self.check_ready_cannot_be_discarded('stop')
