"""Trusted say and status across synthetic machines (stub-verified only)."""
import copy
import unittest
from unittest import mock

import test_domain_diagnostics as DD
from test_domain_diagnostics import COMM_KEYS, REASON_CODES


COORDINATOR = 'w1:p1'
HANDLER = 'w1:p3'
TARGET = 'w2:p9'
MACHINE = 'lab'
DISPLAY = 'Lab Remote'


class TestSayAndStatusCanonical(unittest.TestCase):
    def setUp(self):
        self.h = DD.DiagnosticsCase('runTest')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.addCleanup(self.h.tearDown)
        self.world = self.h.make_remote_fixture()
        self.world.profiles = [{'id': MACHINE, 'label': DISPLAY, 'enabled': True}]
        # The initial metadata read accepts either selector. Keep the original
        # machine argument in World.calls and the trust binding only under lab.
        self.world.panes[DISPLAY] = self.world.panes[MACHINE]
        self.world.agents[DISPLAY] = self.world.agents[MACHINE]
        self.world.widths[DISPLAY, TARGET] = 120

    def _add_handler(self):
        pane = copy.deepcopy(self.world.panes[None][0])
        agent = copy.deepcopy(self.world.agents[None][0])
        pane['label'] = 'hao-lumen-analyst-#trusted'
        agent['name'] = 'lumen'
        session = 'sess-w1_p3'
        for item in (pane, agent):
            item.update(pane_id=HANDLER, terminal_id='term-w1_p3')
            item['agent_session']['value'] = session
        self.world.panes[None].append(pane)
        self.world.agents[None].append(agent)
        self.world.widths[HANDLER] = 120

        table = self.h.binding_table()
        key = 'local|' + HANDLER
        record = copy.deepcopy(table['bindings']['local|' + COORDINATOR])
        record.update(pane_id=HANDLER, name='lumen', role='analyst', grant_id='3' * 32)
        record['session']['value'] = DD._digest(table['salt'], key, session)
        table['bindings'][key] = record
        DD.ledger_module().write_trust_bindings(table)

    def _say(self, machine, caller=COORDINATOR, *, strict=True, target=TARGET, allowed=True):
        args = ['say', target, 'Synthetic progress update', '--json']
        if machine is not None:
            args.extend(['--machine', machine])
        if strict:
            args.append('--strict')
        start = len(self.world.calls)
        rc, out, err = self.h.run_world(
            self.world, args, env={'HERDR_PANE_ID': caller, 'HAO_EGRESS_CONFIG': None,
                                  'HAO_STATE_DIR': self.h.state})
        prompts = [(m, a[2]) for m, a in self.world.calls[start:]
                   if a[:2] == ('agent', 'prompt')]
        if allowed:
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(self.h.json_payload(out, err).get('pane_id'), target)
            self.assertEqual(prompts, [(MACHINE if machine else None, target)])
        else:
            self.assertNotEqual(rc, 0, (out, err))
            self.assertEqual(prompts, [])

    def _status(self, caller=HANDLER):
        rc, out, err = self.h.status(self.world, TARGET, caller=caller,
                                     extra_args=['--machine', MACHINE])
        self.assertEqual(rc, 0, (out, err))
        data = self.h.json_payload(out, err)
        self.assertEqual(data.get('caller_binding'), 'active')
        if caller == HANDLER:
            self.assertNotIn('binding', data)
            self.assertNotIn('binding_hint', data)
        self.assertIn('communication', data)
        comm = data['communication']
        self.assertEqual(set(comm), COMM_KEYS)
        self.assertEqual(comm['route'], 'remote_peer')
        for key in ('say_reason', 'ask_reason'):
            self.assertIn(comm[key], REASON_CODES)
        return data, comm

    def test_strict_display_name_uses_canonical_grant_and_prompt(self):
        with mock.patch.object(DD.hao, '_verify_trusted_pane',
                               wraps=DD.hao._verify_trusted_pane) as verify:
            self._say(DISPLAY)
        checks = [c.kwargs for c in verify.call_args_list if c.args and c.args[0] == TARGET]
        self.assertTrue(checks)
        self.assertTrue(all(c.get('machine') == MACHINE for c in checks))
        self.assertEqual({bool(c.get('in_trust_lock')) for c in checks}, {False, True})

    def test_strict_display_and_id_each_deliver_once(self):
        for selector in (DISPLAY, MACHINE):
            with self.subTest(selector=selector):
                self._say(selector)
        prompts = [m for m, a in self.world.calls if a[:2] == ('agent', 'prompt')]
        self.assertEqual(prompts, [MACHINE, MACHINE])

    def test_non_strict_display_delivers_once(self):
        self._say(DISPLAY, strict=False)

    def test_unavailable_or_ambiguous_selectors_never_deliver(self):
        self.world.profiles.extend([
            {'id': 'lab-off', 'label': 'Off Display', 'enabled': False},
            {'id': 'lab2', 'label': 'Dup Display', 'enabled': True},
            {'id': 'lab3', 'label': 'Dup Display', 'enabled': True},
        ])
        for selector in ('no-such-display', 'Off Display', 'lab-off', 'Dup Display'):
            with self.subTest(selector=selector):
                # Even available pane metadata cannot authorize a bad selector.
                self.world.panes[selector] = self.world.panes[MACHINE]
                self.world.agents[selector] = self.world.agents[MACHINE]
                self.world.widths[selector, TARGET] = 120
                self._say(selector, allowed=False)

    def test_ordinary_remote_say_skips_inventory(self):
        self.world.pane(TARGET, MACHINE)['label'] = 'hao-raven-analyst'
        self._say(MACHINE, caller=None, strict=False)
        self.assertFalse(any(a[:2] == ('machine', 'list') for _, a in self.world.calls))

    def test_local_trusted_say_skips_inventory(self):
        self._add_handler()
        self._say(None, target=HANDLER)
        self.assertFalse(any(a[:2] == ('machine', 'list') for _, a in self.world.calls))

    def test_handler_status_agrees_with_delivery_and_coordinator(self):
        self._add_handler()
        _, handler = self._status()
        self._say(MACHINE, caller=HANDLER, strict=False)
        data, coordinator = self._status(COORDINATOR)
        self.assertEqual(data.get('binding'), 'active')
        for comm in (coordinator, handler):
            self.assertIs(comm['can_say'], True)
            self.assertEqual(comm['say_reason'], 'ready')
        self.assertEqual(handler, coordinator)

    def test_handler_unbound_target_is_not_ready(self):
        self._add_handler()
        self.h.remove_binding('machine:lab|' + TARGET)
        _, comm = self._status()
        self.assertIs(comm['can_say'], False)
        self.assertEqual(comm['say_reason'], 'target_unbound')
        self.assertEqual(comm['repair_side'], 'target')
        self._say(MACHINE, caller=HANDLER, strict=False, allowed=False)

    def test_handler_unverifiable_target_recovers(self):
        self._add_handler()
        for case in ('invalid', 'unreadable'):
            options = ({'return_value': {'binding': 'invalid', 'binding_hint': 'x'}}
                       if case == 'invalid' else {'side_effect': RuntimeError('unreadable')})
            with self.subTest(case=case), mock.patch.object(
                    DD.hao, '_status_binding_fields', **options):
                _, comm = self._status()
                self.assertIs(comm['can_say'], False)
                self.assertIs(comm['can_ask'], False)
                self.assertNotEqual(comm['say_reason'], 'target_unbound')
                self.assertEqual(comm['say_reason'], 'unverified')
                self.assertEqual(comm['ask_reason'], 'unverified')
                self.assertEqual(comm['evidence'], 'unverified')
                self.assertEqual(comm['repair_side'], 'target')
        _, recovered = self._status()
        self.assertIs(recovered['can_say'], True)
        self.assertEqual(recovered['say_reason'], 'ready')

    def test_plain_status_and_handler_task_pull_visibility(self):
        self._add_handler()
        rc, out, err = self.h.run_world(
            self.world, ['status', TARGET, '--machine', MACHINE, '--json'],
            env={'HERDR_PANE_ID': HANDLER, 'HAO_EGRESS_CONFIG': None,
                 'HAO_STATE_DIR': self.h.state})
        self.assertEqual(rc, 0, (out, err))
        plain = self.h.json_payload(out, err)
        for key in ('communication', 'task_pull', 'binding', 'binding_hint'):
            self.assertNotIn(key, plain)
        data, _ = self._status()
        self.assertIn('task_pull', data)
        self.assertEqual(set(data['task_pull']), {'state', 'configured', 'end_to_end', 'reason'})
        self.assertEqual(data['task_pull']['end_to_end'], 'unverified')
