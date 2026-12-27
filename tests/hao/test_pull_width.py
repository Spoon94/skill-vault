"""Offline v2 pull regression: Herdr selects rendered rows before unwrapping."""
import json
from pathlib import Path
import unittest
from unittest import mock

import test_remote_peer as RP
from test_pull_lifecycle import PullCase
from test_task_pull import ADAPTER


def recent_unwrapped(screen, columns, limit):
    """The signed adapter frame is ASCII, so each character takes one column."""
    rows = []
    for line in screen.splitlines():
        chunks = [line[i:i + columns] for i in range(0, len(line), columns)] or ['']
        chunks[-1] += '\n'
        rows.extend(chunks)
    return len(rows), ''.join(rows[-limit:])


class TestPullWidth(unittest.TestCase):
    def setUp(self):
        self.f = PullCase('runTest')
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.history = None
        self.missing_layout = False
        self.reads = []
        self.original = self.f._fake
        patcher = mock.patch.object(self.f, '_fake', side_effect=self.render)
        patcher.start()
        self.addCleanup(patcher.stop)

    def resize(self, columns):
        self.f.o_world['widths'][RP.M][ADAPTER] = columns
        self.f.r_world['widths']['local'][ADAPTER] = columns
        self.f.save_worlds()

    def render(self, side, args, machine=None):
        if side == 'o' and machine == RP.M:
            if self.missing_layout and args == ['pane', 'layout', '--pane', ADAPTER]:
                return 8, '', 'unknown adapter width'
            if args[:3] == ['pane', 'read', ADAPTER]:
                if args[3:6] != ['--source', 'recent-unwrapped', '--lines']:
                    self.reads.append((0, 0, 0))
                    return 8, '', 'bounded recent-unwrapped read required'
                count = int(args[6])
                width = self.f.o_world['widths'][RP.M][ADAPTER]
                limit = min(count, self.history) if self.history else count
                rows, text = recent_unwrapped(self.f.screen, width, limit)
                self.reads.append((width, count, rows))
                return 0, text, ''
        return self.original(side, args, machine)

    def stage(self, width, text, *, resize_to=None):
        self.resize(width)
        self.assertEqual(self.f.o_world['widths'][RP.M][RP.R_PANE], 120)
        task = self.f.dispatch('{"objective":"Check synthetic text"}', ['--task'])
        self.sid = task['shortid']
        self.card = task['card_id']
        self.text = text
        if resize_to is not None:
            self.resize(resize_to)
        rc, out, err = self.f.r_done(self.sid, text)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)['status'], 'ready')
        self.reads.clear()

    def check_seat(self, occupied):
        files = (Path(self.f.o_domain) / 'receipt-occupancy').glob('occ-*.json')
        self.assertEqual([json.loads(p.read_bytes())['sid'] for p in files],
                         [self.sid] if occupied else [])
        self.assertEqual(len(Path(self.f.o_log).read_text().splitlines()), 1)
        self.assertEqual(self.f.o_task_files(), [self.sid + '.json'])

    def check_read_limits(self):
        # Allow framing slack around the existing 128 KiB adapter read budget.
        for columns, count, _ in self.reads:
            self.assertGreater(count, 0)
            self.assertLessEqual(count, (128 * 1024 + columns - 1) // columns + 2)

    def claim(self):
        self.reads.clear()
        rc, out, err = self.f.o_wait(self.sid, timeout=5)
        self.assertTrue(self.reads)
        self.check_read_limits()
        width, requested, rows = max(self.reads, key=lambda read: (read[2], read[1]))
        self.assertEqual(rc, 0, (width, requested, rows, err))
        self.assertGreaterEqual(requested, rows)
        result = json.loads(out)
        self.assertEqual(result['summary'], self.text)
        self.assertEqual(result['reply_to'], self.card)
        self.assertEqual(result['review_state'], 'pending_review')
        self.assertEqual(self.f.o_record(self.sid)['status'], 'consumed')
        remote = json.loads(Path(self.f.r_registry_path(self.sid)).read_bytes())
        self.assertEqual(remote['status'], 'acked')
        self.assertNotIn('summary', remote)
        rc, out, err = self.f.o_wait(self.sid)
        self.assertEqual(rc, 3)
        self.assertNotIn(self.text[:32], out + err)
        self.check_seat(False)

    def check_unclaimed(self):
        rc, out, err = self.f.o_wait(self.sid, timeout=3)
        self.assertIn(rc, (4, 8, 11))
        self.assertNotIn(self.text[:32], out + err)
        self.assertEqual(self.f.o_record(self.sid)['status'], 'running')
        remote = json.loads(Path(self.f.r_registry_path(self.sid)).read_bytes())
        self.assertEqual(remote['status'], 'ready')
        self.assertEqual(remote['summary'], self.text)
        self.assertTrue((Path(self.f.o_domain) / 'receipt-origins' /
                         (self.sid + '.json')).is_file())
        self.check_seat(True)
        self.check_read_limits()

    def test_chinese_3780_at_40(self):
        self.stage(40, '验' * 3780)
        self.claim()

    def test_chinese_3780_at_80(self):
        self.stage(80, '验' * 3780)
        self.claim()

    def test_chinese_4000_at_40(self):
        self.stage(40, '核' * 4000)
        self.claim()

    def test_chinese_4000_at_80(self):
        self.stage(80, '核' * 4000)
        self.claim()

    def test_max_utf8_at_40(self):
        self.stage(40, '\U00020000' * 4000)
        self.assertEqual(len(self.text.encode('utf-8')), 16000)
        self.claim()

    def test_max_utf8_at_80(self):
        self.stage(80, '\U00020000' * 4000)
        self.claim()

    def test_adapter_shrinks_before_wait(self):
        self.stage(80, '核' * 4000, resize_to=40)
        self.claim()

    def test_unknown_adapter_width_preserves_original_task(self):
        self.stage(80, '验' * 3780)
        self.missing_layout = True
        self.check_unclaimed()
        self.missing_layout = False
        self.claim()

    def test_truncated_history_then_retry_same_id(self):
        self.stage(40, '验' * 3780)
        self.history = 100
        self.check_unclaimed()
        self.assertTrue(any(rows > self.history for _, _, rows in self.reads))
        self.history = None
        self.resize(80)
        self.claim()
