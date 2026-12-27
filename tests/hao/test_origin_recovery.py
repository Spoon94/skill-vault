"""Regression checks for the origin lifecycle, using synthetic local fixture processes."""
import contextlib
import json
import os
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

    def occupancy(self):
        path = Path(self.f.o_domain) / 'receipt-occupancy'
        return sorted(json.loads(item.read_text())['sid']
                      for item in path.glob('occ-*.json'))

    def locator(self, sid):
        return Path(self.f.o_domain) / 'receipt-origins' / (sid + '.json')

    def test_unknown_prompt_ready_rejects_retry_until_explicit_wait(self):
        original = self.f._fake

        def lose(who, args, machine=None):
            response = original(who, args, machine)
            if args[:2] == ['agent', 'prompt']:
                return 8, '', 'connection closed'
            return response

        with mock.patch.object(self.f, '_fake', side_effect=lose):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertEqual(rc, 8, (out, err))
        sid = json.loads(out)['shortid']
        self.assertEqual(self.f.o_record(sid)['delivery_state'],
                         'pending_verification')
        self.assertEqual(self.f.r_done(sid, 'sample')[0], 0)
        before_record = self.f.o_record(sid)
        rc, out, err = self.f.run_side('o', self.args)
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(self.occupancy(), [sid])
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)
        self.assertEqual(self.f.o_record(sid), before_record)
        self.assertEqual(self.remote_status(sid), 'ready')
        rc, out, err = self.f.o_wait(sid)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)['summary'], 'sample')
        self.assertEqual(self.f.o_record(sid)['status'], 'consumed')
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)

    def test_running_child_remains_occupied_after_a_claim(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'first')[0], 0)
        env = {'HAO_STATE_DIR': str(Path(self.f.tmp.name) / 'other')}
        child = self.ask(env)
        self.assertNotEqual(child, sid)
        self.assertEqual(self.f.o_wait(sid)[0], 0)
        self.assertEqual(self.occupancy(), [child])
        self.assertEqual(self.remote_status(child), 'registered')
        child_rec = json.loads(
            (Path(env['HAO_STATE_DIR']) / (child + '.json')).read_text())
        self.assertEqual(child_rec['status'], 'running')
        before_o = self.f.o_task_files()
        before_r = self.f.r_files()
        self.assertEqual(self.f.run_side('o', self.args)[0], 6)
        self.assertEqual(self.occupancy(), [child])
        self.assertEqual(self.remote_status(child), 'registered')
        self.assertEqual(self.f.o_task_files(), before_o)
        self.assertEqual(self.f.r_files(), before_r)
        self.assertEqual(self.f.r_done(child, 'second')[0], 0)
        rc, out, err = self.f.o_wait(child)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)['summary'], 'second')
        self.assertEqual(self.occupancy(), [])

    def test_stop_waits_dry_run_is_read_only(self):
        sid = self.ask()
        record = Path(self.f.o_record_path(sid))
        locator = self.locator(sid)
        registry = Path(self.f.r_registry_path(sid))
        snapshots = {p: p.read_bytes() for p in (record, locator, registry)}
        occ_dir = Path(self.f.o_domain) / 'receipt-occupancy'
        occ_before = {p.name: p.read_bytes() for p in occ_dir.glob('occ-*.json')}
        log_before = Path(self.f.o_log).read_bytes()
        rc, out, err = self.f.run_side(
            'o', ['stop', RP.R_PANE, '--waits', '--machine', RP.M,
                  '--dry-run', '--json'])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.remote_status(sid), 'registered')
        self.assertEqual(self.occupancy(), [sid])
        self.assertEqual(Path(self.f.o_log).read_bytes(), log_before)
        for path, data in snapshots.items():
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(
            {p.name: p.read_bytes() for p in occ_dir.glob('occ-*.json')},
            occ_before)

    def test_arm_commit_failure_compensates_without_prompt(self):
        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original = ledger.Ledger._controlled_txn

        def interrupt(ledger_obj, sid, fn, *args, **kwargs):
            if fn.__name__ == 'arm':
                raise OSError('synthetic interruption')
            return original(ledger_obj, sid, fn, *args, **kwargs)

        with mock.patch.object(ledger.Ledger, '_controlled_txn', interrupt):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertNotEqual(rc, 0)
        self.assertFalse(Path(self.f.o_log).exists())
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(self.remote_status(sid), 'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'cancelled')
        self.assertEqual(self.f.o_record(sid)['delivery_state'],
                         'not_delivered')
        self.assertEqual(self.occupancy(), [])
        self.assertFalse(self.locator(sid).exists())

    def test_locked_reauth_failure_compensates_outside_lock(self):
        hao = RP.hao
        original_auth = hao._pull_authorized
        original_lock = hao._trust_mutation_lock
        pull_mod = hao._load_module('hao_pull', 'pull.py')
        original_exchange = pull_mod.exchange
        state = {'locked_calls': 0, 'depth': 0, 'cancel_depths': []}

        def auth(rec, locked=False):
            if locked:
                state['locked_calls'] += 1
                if state['locked_calls'] >= 2:
                    return False
            return original_auth(rec, locked=locked)

        @contextlib.contextmanager
        def lock_wrap(timeout=None):
            state['depth'] += 1
            try:
                with original_lock(timeout=timeout):
                    yield
            finally:
                state['depth'] -= 1

        def exchange_wrap(h, machine, op, rec, *args, **kwargs):
            if op == 'cancel':
                state['cancel_depths'].append(state['depth'])
            return original_exchange(h, machine, op, rec, *args, **kwargs)

        with mock.patch.object(hao, '_pull_authorized', side_effect=auth), \
                mock.patch.object(hao, '_trust_mutation_lock',
                                  side_effect=lock_wrap), \
                mock.patch.object(pull_mod, 'exchange',
                                  side_effect=exchange_wrap):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertNotEqual(rc, 0)
        self.assertFalse(Path(self.f.o_log).exists())
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(self.remote_status(sid), 'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'cancelled')
        self.assertEqual(self.occupancy(), [])
        self.assertFalse(self.locator(sid).exists())
        self.assertTrue(state['cancel_depths'])
        self.assertTrue(all(d == 0 for d in state['cancel_depths']), state)

    def test_arm_failure_unconfirmed_compensation_preserves_seat(self):
        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original = ledger.Ledger._controlled_txn

        def interrupt(ledger_obj, sid, fn, *args, **kwargs):
            if fn.__name__ == 'arm':
                raise OSError('synthetic interruption')
            return original(ledger_obj, sid, fn, *args, **kwargs)

        pull_mod = RP.hao._load_module('hao_pull', 'pull.py')
        original_exchange = pull_mod.exchange

        def fail_cancel(h, machine, op, rec, *args, **kwargs):
            if op == 'cancel':
                raise pull_mod.PullError(8)
            return original_exchange(h, machine, op, rec, *args, **kwargs)

        with mock.patch.object(ledger.Ledger, '_controlled_txn', interrupt), \
                mock.patch.object(pull_mod, 'exchange', fail_cancel):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertEqual(rc, 8, (out, err))
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(json.loads(out).get('shortid'), sid)
        self.assertEqual(self.remote_status(sid), 'registered')
        self.assertEqual(self.f.o_record(sid)['status'], 'running')
        self.assertEqual(self.occupancy(), [sid])
        self.assertTrue(self.locator(sid).exists())
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertEqual(self.f.run_side('o', self.args)[0], 6)
        self.assertFalse(Path(self.f.o_log).exists())

    def test_failure_write_not_released(self):
        original = self.f._fake

        def reject(who, args, machine=None):
            if args[:2] == ['agent', 'prompt']:
                return 8, '', json.dumps(
                    {'error': {'code': 'agent_pane_not_found'}})
            return original(who, args, machine)

        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        with mock.patch.object(self.f, '_fake', side_effect=reject), \
                mock.patch.object(ledger.Ledger, 'mark_controlled_failed',
                                  side_effect=OSError('interruption')):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertEqual(rc, 8, (out, err))
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(json.loads(out).get('shortid'), sid)
        self.assertEqual(self.remote_status(sid), 'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'running')
        self.assertEqual(self.occupancy(), [sid])
        self.assertTrue(self.locator(sid).exists())
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertEqual(self.f.run_side('o', self.args)[0], 6)

    def test_failure_unchanged_not_released(self):
        original = self.f._fake

        def reject(who, args, machine=None):
            if args[:2] == ['agent', 'prompt']:
                return 8, '', json.dumps(
                    {'error': {'code': 'agent_pane_not_found'}})
            return original(who, args, machine)

        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        with mock.patch.object(self.f, '_fake', side_effect=reject), \
                mock.patch.object(
                    ledger.Ledger, 'mark_controlled_failed',
                    return_value={'changed': False, 'status': 'running'}):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertEqual(rc, 8, (out, err))
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(json.loads(out).get('shortid'), sid)
        self.assertEqual(self.remote_status(sid), 'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'running')
        self.assertEqual(self.occupancy(), [sid])
        self.assertTrue(self.locator(sid).exists())
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertEqual(self.f.run_side('o', self.args)[0], 6)

    def test_failure_unchanged_but_committed_cancelled_releases(self):
        original = self.f._fake

        def reject(who, args, machine=None):
            if args[:2] == ['agent', 'prompt']:
                return 8, '', json.dumps(
                    {'error': {'code': 'agent_pane_not_found'}})
            return original(who, args, machine)

        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original_mark = ledger.Ledger.mark_controlled_failed

        def mark_then_unchanged(ledger_obj, sid, token, *args, **kwargs):
            original_mark(ledger_obj, sid, token, *args, **kwargs)
            return {'changed': False, 'status': 'cancelled'}

        with mock.patch.object(self.f, '_fake', side_effect=reject), \
                mock.patch.object(ledger.Ledger, 'mark_controlled_failed',
                                  mark_then_unchanged):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertEqual(rc, 8, (out, err))
        self.assertIn('remote prompt was not delivered', out + err)
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(self.remote_status(sid), 'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'cancelled')
        self.assertEqual(self.occupancy(), [])
        self.assertFalse(self.locator(sid).exists())
        self.assertFalse(Path(self.f.o_log).exists())

    def test_mark_failed_done_keeps_locator(self):
        sid = self.interrupt_claim()
        locator = self.locator(sid)
        self.assertTrue(locator.exists())
        record = self.f.o_record(sid)
        self.assertEqual(record['status'], 'done')
        env = {k: v for k, v in self.f.side_env('o').items()
               if v is not None}
        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        with mock.patch.dict(os.environ, env, clear=False):
            result = ledger.Ledger().mark_controlled_failed(
                sid, record['token'])
            self.assertFalse(
                isinstance(result, dict) and result.get('changed') is True)
            self.assertEqual(self.f.o_record(sid)['status'], 'done')
            self.assertTrue(locator.exists())
            with self.assertRaises(ledger.ControlledTransitionError):
                ledger.Ledger().mark_controlled_failed(
                    sid, 'hao-' + '0' * 16)
            self.assertTrue(locator.exists())
            self.assertEqual(self.occupancy(), [sid])

    def test_confirmed_directory_sync(self):
        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original = ledger.Ledger._controlled_txn
        sync = os.fsync
        failed = []

        def fail_once(fd):
            if not failed and os.path.samestat(
                    os.fstat(fd), os.stat(self.f.o_state)):
                failed.append(True)
                raise OSError('synthetic directory sync failure')
            return sync(fd)

        def inject(ledger_obj, sid, fn, *args, **kwargs):
            if fn.__name__ == 'confirmed':
                with mock.patch.object(os, 'fsync', fail_once):
                    return original(ledger_obj, sid, fn, *args, **kwargs)
            return original(ledger_obj, sid, fn, *args, **kwargs)

        with mock.patch.object(ledger.Ledger, '_controlled_txn', inject):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertTrue(failed)
        sid = json.loads(out)['shortid']
        self.assertEqual(self.f.r_done(sid, 'synthetic sample')[0], 0)
        if rc != 0:
            self.assertEqual(self.f.run_side('o', self.args)[0], 6)
            self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)
        self.assertEqual(self.f.o_wait(sid)[0], 0)

    def test_confirmed_directory_sync_unconfirmed_requires_wait(self):
        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original = ledger.Ledger._controlled_txn
        sync = os.fsync
        failed = []
        active = {'on': False}

        def fail_dir(fd):
            if active['on'] and os.path.samestat(
                    os.fstat(fd), os.stat(self.f.o_state)):
                failed.append(True)
                raise OSError('synthetic directory sync failure')
            return sync(fd)

        def inject(ledger_obj, sid, fn, *args, **kwargs):
            if fn.__name__ == 'confirmed':
                active['on'] = True
            return original(ledger_obj, sid, fn, *args, **kwargs)

        with mock.patch.object(ledger.Ledger, '_controlled_txn', inject), \
                mock.patch.object(os, 'fsync', fail_dir):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertTrue(failed)
        self.assertEqual(rc, 8, (out, err))
        sid = json.loads(out)['shortid']
        self.assertEqual(self.f.o_record(sid)['status'], 'running')
        self.assertEqual(self.f.o_record(sid)['delivery_state'],
                         'pending_verification')
        self.assertEqual(self.occupancy(), [sid])
        self.assertTrue(self.locator(sid).exists())
        self.assertEqual(self.remote_status(sid), 'registered')
        prompts = Path(self.f.o_log).read_text().splitlines()
        self.assertEqual(len(prompts), 1)
        self.assertEqual(self.f.run_side('o', self.args)[0], 6)
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)
        self.assertEqual(self.f.r_done(sid, 'synthetic sample')[0], 0)
        rc, out, err = self.f.o_wait(sid)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)['summary'], 'synthetic sample')
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)

    def test_ack_retry_alias(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'synthetic sample')[0], 0)
        with mock.patch.object(RP.hao, '_pull_ack', return_value=None):
            self.assertEqual(self.f.o_wait(sid)[0], 0)
        self.assertIn('pull_ack', self.f.o_record(sid))
        args = ['wait', RP.R_PANE, sid, '--machine', RP.M_LABEL, '--json']
        env = {'HAO_STATE_DIR': str(Path(self.f.tmp.name) / 'other')}
        rc, out, err = self.f.run_side('o', args, env)
        self.assertEqual(rc, 3, (out, err))
        self.assertNotIn('synthetic sample', out + err)
        self.assertEqual(json.loads(
            Path(self.f.r_registry_path(sid)).read_text())['status'], 'acked')
        self.assertNotIn('pull_ack', self.f.o_record(sid))

    def test_ack_retry_alias_drift_not_confirmed(self):
        sid = self.ask()
        self.assertEqual(self.f.r_done(sid, 'synthetic sample')[0], 0)
        with mock.patch.object(RP.hao, '_pull_ack', return_value=None):
            self.assertEqual(self.f.o_wait(sid)[0], 0)
        self.f.o_world['profiles'].append(
            {'id': 'other-id', 'label': RP.M_LABEL, 'enabled': True})
        self.f.save_worlds()
        args = ['wait', RP.R_PANE, sid, '--machine', RP.M_LABEL, '--json']
        env = {'HAO_STATE_DIR': str(Path(self.f.tmp.name) / 'other')}
        rc, out, err = self.f.run_side('o', args, env)
        self.assertNotEqual(rc, 0)
        self.assertNotIn('synthetic sample', out + err)
        self.assertEqual(self.remote_status(sid), 'ready')
        self.assertIn('pull_ack', self.f.o_record(sid))

    def _reject_prompt_fake(self):
        original = self.f._fake

        def reject(who, args, machine=None):
            if args[:2] == ['agent', 'prompt']:
                return 8, '', json.dumps(
                    {'error': {'code': 'agent_pane_not_found'}})
            return original(who, args, machine)
        return reject

    def test_cancel_directory_sync_unconfirmed_preserves_seat(self):
        sync = os.fsync
        failed = []
        active = {'on': False}

        def fail_dir(fd):
            if active['on'] and os.path.samestat(
                    os.fstat(fd), os.stat(self.f.o_state)):
                failed.append(True)
                raise OSError('synthetic directory sync failure')
            return sync(fd)

        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original_mark = ledger.Ledger.mark_controlled_failed

        def mark_wrap(ledger_obj, sid, token, *args, **kwargs):
            active['on'] = True
            return original_mark(ledger_obj, sid, token, *args, **kwargs)

        with mock.patch.object(self.f, '_fake',
                               side_effect=self._reject_prompt_fake()), \
                mock.patch.object(os, 'fsync', fail_dir), \
                mock.patch.object(ledger.Ledger, 'mark_controlled_failed',
                                  mark_wrap):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertTrue(failed)
        self.assertEqual(rc, 8, (out, err))
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(json.loads(out).get('shortid'), sid)
        self.assertEqual(self.remote_status(sid), 'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'running')
        self.assertEqual(self.f.o_record(sid)['delivery_state'],
                         'pending_verification')
        self.assertEqual(self.occupancy(), [sid])
        self.assertTrue(self.locator(sid).exists())
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertEqual(self.f.run_side('o', self.args)[0], 6)

    def test_cancel_directory_sync_confirmed_releases(self):
        sync = os.fsync
        failed = []
        dir_syncs = []
        active = {'on': False}

        def fail_once(fd):
            if active['on'] and os.path.samestat(
                    os.fstat(fd), os.stat(self.f.o_state)):
                dir_syncs.append(True)
                if not failed:
                    failed.append(True)
                    raise OSError('synthetic directory sync failure')
            return sync(fd)

        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original_mark = ledger.Ledger.mark_controlled_failed

        def mark_wrap(ledger_obj, sid, token, *args, **kwargs):
            active['on'] = True
            return original_mark(ledger_obj, sid, token, *args, **kwargs)

        with mock.patch.object(self.f, '_fake',
                               side_effect=self._reject_prompt_fake()), \
                mock.patch.object(os, 'fsync', fail_once), \
                mock.patch.object(ledger.Ledger, 'mark_controlled_failed',
                                  mark_wrap):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertTrue(failed)
        self.assertGreaterEqual(len(dir_syncs), 2)
        self.assertEqual(rc, 8, (out, err))
        self.assertIn('remote prompt was not delivered', out + err)
        sid, = [p[:-5] for p in self.f.o_task_files()]
        self.assertEqual(self.remote_status(sid), 'cancelled')
        self.assertEqual(self.f.o_record(sid)['status'], 'cancelled')
        self.assertEqual(self.occupancy(), [])
        self.assertFalse(self.locator(sid).exists())
        self.assertFalse(Path(self.f.o_log).exists())

    def test_synced_confirmed_extra_sync_failure_never_reissues(self):
        ledger = RP.hao._load_module('hao_ledger', 'ledger.py')
        original = ledger.Ledger._controlled_txn
        sync = os.fsync
        state = {'active': False, 'count': 0}

        def fail_extra(fd):
            if state['active'] and os.path.samestat(
                    os.fstat(fd), os.stat(self.f.o_state)):
                state['count'] += 1
                if state['count'] > 1:
                    raise OSError('synthetic sync failure')
            return sync(fd)

        def inject(ledger_obj, sid, fn, *args, **kwargs):
            if fn.__name__ == 'confirmed':
                state['active'] = True
            return original(ledger_obj, sid, fn, *args, **kwargs)

        with mock.patch.object(ledger.Ledger, '_controlled_txn', inject), \
                mock.patch.object(os, 'fsync', fail_extra):
            rc, out, err = self.f.run_side('o', self.args)
        self.assertGreaterEqual(state['count'], 1)
        sid = json.loads(out)['shortid']
        self.assertEqual(self.f.r_done(sid, 'synthetic sample')[0], 0)
        if rc != 0:
            self.assertEqual(rc, 8, (out, err))
            self.assertEqual(self.f.run_side('o', self.args)[0], 6)
            self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)
        self.assertEqual(self.f.o_wait(sid)[0], 0)
        self.assertEqual(self.f.o_wait(sid)[0], 3)
