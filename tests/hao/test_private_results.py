"""Non-echoing result delivery for local high-trust assignments."""
import io
import json
from pathlib import Path
import stat

from test_task_review import _IssueBase, _NoReadSpy, _copy_spec


class TestPrivateResult(_IssueBase):
    def ask_private(self, world, target='w1:p3', *extra):
        return self.run_env(world, ['ask', target, json.dumps(_copy_spec()),
                                     '--task', '--protect-result', *extra, '--json'])

    def task(self, world):
        rc, out, err = self.ask_private(world)
        self.assertEqual(rc, 0, (out, err))
        sid = self._json_one(out)['shortid']
        prompt = self._last_prompt(world, 'w1:p3')
        self.assertIn('--summary-stdin', prompt)
        self.assertNotIn('--summary=', prompt)
        return sid

    def deliver(self, world, sid, data):
        return self.run_env(world, ['done', sid, '--summary-stdin', '--json'],
                            'w1:p3', stdin=io.StringIO(data))

    def test_private_delivery_has_no_terminal_body(self):
        world = self.fresh()
        sid = self.task(world)
        text = 'private synthetic answer 7429'
        rc, out, err = self.deliver(world, sid, text)
        self.assertEqual(rc, 0, (out, err))
        self.assertNotIn(text, out + err)
        self.assertNotIn(text.encode(), self._read_bytes(self._task_path(sid)))
        rc, out, err = self.run_env(world, ['wait', 'w1:p3', sid, '--json'])
        self.assertEqual(rc, 0, (out, err))
        self.assertNotIn(text, out + err)
        result = self._json_one(out)
        self.assertNotIn('summary', result)
        self.assertTrue(result['result_protected'])
        self.assertEqual(result['review_state'], 'pending_review')
        body = Path(self.case.state) / '.private-results' / (result['result_handle'] + '.body')
        self.assertEqual(stat.S_IMODE(body.stat().st_mode), 0o600)
        self.assertEqual(body.read_text(), text)
        self.assertNotIn(text.encode(), self._read_bytes(self._task_path(sid)))
        self.assertEqual(self.run_env(world, ['wait', 'w1:p3', sid, '--json'])[0], 3)
        self.assertEqual(self.run_env(world, ['result', 'abc123abc123', '--file', str(body),
                                              '--allow-any-path', '--json'])[0], 11)

    def test_missing_or_changed_body_cannot_be_claimed(self):
        world = self.fresh()
        sid = self.task(world)
        self.assertEqual(self.deliver(world, sid, 'original')[0], 0)
        body = next((Path(self.case.state) / '.private-results').glob('*.body'))
        body.write_text('replaced')
        for _ in range(2):
            rc, out, err = self.run_env(world, ['wait', 'w1:p3', sid, '--json'])
            self.assertNotEqual(rc, 0)
            self.assertNotIn('replaced', out + err)
            self.assertEqual(self._read_json(self._task_path(sid))['status'], 'done')
            body.unlink(missing_ok=True)

    def test_wrong_executor_and_plain_summary_refused(self):
        world = self.fresh()
        sid = self.task(world)
        rc, out, err = self.run_env(world, ['done', sid, '--summary-stdin', '--json'],
                                     'w1:p2', stdin=_NoReadSpy())
        self.assertEqual(rc, 11, (out, err))
        rc, out, err = self.run_env(world, ['done', sid, '--summary', 'private marker', '--json'], 'w1:p3')
        self.assertEqual(rc, 11, (out, err))
        self.assertNotIn('private marker', out + err)
        self.assertEqual(self._read_json(self._task_path(sid))['status'], 'running')

    def test_private_routes_fail_before_delivery(self):
        world = self.fresh()
        self.assertEqual(self.ask_private(world, 'w1:p2')[0], 11)
        self.assertEqual(self.ask_private(world, 'w1:p3', '--machine', 'lab')[0], 11)
        self.assertEqual(self._prompt_count(world), 0)
        self.assertEqual(self._task_files(), [])
