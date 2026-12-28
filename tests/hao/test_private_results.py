"""Non-echoing result delivery for local high-trust assignments."""
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import time

from test_task_review import _IssueBase, _NoReadSpy, _copy_spec


class TestPrivateResult(_IssueBase):
    def ask_private(self, world, target='w1:p3', *extra, extra_env=None):
        return self.run_env(world, ['ask', target, json.dumps(_copy_spec()),
                                     '--task', '--protect-result', *extra, '--json'],
                            extra_env=extra_env)

    def task(self, world):
        rc, out, err = self.ask_private(world)
        self.assertEqual(rc, 0, (out, err))
        sid = self._json_one(out)['shortid']
        prompt = self._last_prompt(world, 'w1:p3')
        self.assertIn('--summary-stdin', prompt)
        self.assertNotIn('--summary=', prompt)
        return sid

    def deliver(self, world, sid, data, extra_env=None):
        return self.run_env(world, ['done', sid, '--summary-stdin', '--json'],
                            'w1:p3', extra_env=extra_env,
                            stdin=io.StringIO(data))

    def _private_body(self, handle):
        return Path(self.case.state) / '.private-results' / (handle + '.body')

    def _claim_private(self, world, text='private synthetic answer 7429'):
        sid = self.task(world)
        rc_d, out_d, err_d = self.deliver(world, sid, text)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        rc_w, out_w, err_w = self.run_env(world, ['wait', 'w1:p3', sid, '--json'])
        self.assertEqual(rc_w, 0, (out_w, err_w))
        wdata = self._json_one(out_w, err_w)
        handle = wdata['result_handle']
        return sid, handle, self._private_body(handle)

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

    def test_non_private_0755_task_dir_refused_before_dispatch(self):
        world = self.fresh()
        with tempfile.TemporaryDirectory() as d755:
            os.chmod(d755, 0o755)
            rc, out, err = self.ask_private(
                world, 'w1:p3', extra_env={'HAO_STATE_DIR': d755})
            self.assertEqual(rc, 8, (out, err))
            self.assertEqual(self._prompt_count(world), 0)
            self.assertEqual(os.listdir(d755), [])
            self.assertFalse(os.path.lexists(self._occ_path('w1:p3')))
            self.assertEqual(stat.S_IMODE(os.lstat(d755).st_mode), 0o755)

            # Ordinary non-private --task on 0755 directory remains allowed.
            rc_ord, out_ord, err_ord = self.run_env(
                world, ['ask', 'w1:p2', json.dumps(_copy_spec()), '--task', '--json'],
                'w1:p1', extra_env={'HAO_STATE_DIR': d755})
            self.assertEqual(rc_ord, 0, (out_ord, err_ord))
            self.assertEqual(stat.S_IMODE(os.lstat(d755).st_mode), 0o755)

    def test_unsafe_existing_private_results_dir_refused_before_dispatch(self):
        for mode_kind in ('mode_0755', 'symlink', 'regular_file'):
            with self.subTest(kind=mode_kind):
                world = self.fresh()
                priv = Path(self.case.state) / '.private-results'
                with tempfile.TemporaryDirectory() as ext:
                    if mode_kind == 'mode_0755':
                        priv.mkdir(mode=0o755)
                        os.chmod(priv, 0o755)
                    elif mode_kind == 'symlink':
                        os.symlink(ext, priv)
                    else:
                        priv.write_bytes(b'do-not-overwrite')
                        os.chmod(priv, 0o600)

                    rc, out, err = self.ask_private(world, 'w1:p3')
                    self.assertEqual(rc, 8, (mode_kind, out, err))
                    self.assertEqual(self._prompt_count(world), 0)
                    self.assertEqual(self._task_files(), [])
                    self.assertFalse(os.path.lexists(self._occ_path('w1:p3')))

                    st = os.lstat(priv)
                    if mode_kind == 'mode_0755':
                        self.assertTrue(stat.S_ISDIR(st.st_mode))
                        self.assertEqual(stat.S_IMODE(st.st_mode), 0o755)
                    elif mode_kind == 'symlink':
                        self.assertTrue(stat.S_ISLNK(st.st_mode))
                        self.assertEqual(os.readlink(priv), ext)
                    else:
                        self.assertTrue(stat.S_ISREG(st.st_mode))
                        self.assertEqual(priv.read_bytes(), b'do-not-overwrite')

    def test_clean_preserves_unclaimed_and_pending_review_private_bodies(self):
        world = self.fresh()
        sid = self.task(world)
        text = 'private-pending-body-3011'
        self.assertEqual(self.deliver(world, sid, text)[0], 0)
        rec = self._read_json(self._task_path(sid))
        body = self._private_body(rec['result_handle'])
        self.assertTrue(body.is_file())
        body_bytes = body.read_bytes()

        # Unclaimed and unexpired done private result must not be deleted.
        rc_c1, out_c1, err_c1 = self.run_env(world, ['clean', '--all', '--json'])
        self.assertEqual(rc_c1, 0, (out_c1, err_c1))
        self.assertTrue(body.is_file())
        self.assertEqual(body.read_bytes(), body_bytes)

        # Claim succeeds; pending_review private body must still be preserved.
        rc_w, out_w, err_w = self.run_env(world, ['wait', 'w1:p3', sid, '--json'])
        self.assertEqual(rc_w, 0, (out_w, err_w))
        self.assertEqual(self._json_one(out_w)['review_state'], 'pending_review')
        for argv in (['clean', '--all', '--json'], ['clean', '--ttl', '0', '--json']):
            rc_c, out_c, err_c = self.run_env(world, argv)
            self.assertEqual(rc_c, 0, (argv, out_c, err_c))
            self.assertTrue(body.is_file(), argv)
            self.assertEqual(body.read_bytes(), body_bytes)
        rc_s, out_s, err_s = self._review(world, sid, 'show', 'w1:p1')
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertEqual(self._json_one(out_s)['review_state'], 'pending_review')

    def test_clean_removes_accepted_private_body_on_all_or_ttl_and_keeps_review(self):
        for clean_mode in ('all', 'ttl'):
            with self.subTest(mode=clean_mode):
                world = self.fresh()
                marker = f'private-accepted-body-{clean_mode}-5521'
                sid, _handle, body = self._claim_private(world, marker)
                rc_acc, out_acc, err_acc = self._review(
                    world, sid, 'accept', 'w1:p1', stdin_text=self._accept_json(2))
                self.assertEqual(rc_acc, 0, (out_acc, err_acc))

                # Fresh accepted body is retained before TTL when --all is not set.
                if clean_mode == 'ttl':
                    rc_keep, out_keep, err_keep = self.run_env(
                        world, ['clean', '--ttl', '86400', '--json'])
                    self.assertEqual(rc_keep, 0, (out_keep, err_keep))
                    self.assertTrue(body.is_file())
                    past = time.time() - 3600.0
                    for rpath in (self._task_path(sid), self._round_path(sid),
                                  self._state_path(sid)):
                        rec = self._read_json(rpath)
                        for k in ('updated', 'consumed_at', 'accepted_at', 'created_at'):
                            if k in rec and isinstance(rec[k], (int, float)):
                                rec[k] = past
                        self._write_json_600(rpath, rec)
                        os.utime(rpath, (past, past))
                    os.utime(body, (past, past))

                round_before = self._read_bytes(self._round_path(sid))
                state_before = self._read_bytes(self._state_path(sid))
                body_before = body.read_bytes()

                dry_argv = (['clean', '--all', '--dry-run', '--json']
                            if clean_mode == 'all'
                            else ['clean', '--ttl', '60', '--dry-run', '--json'])
                rc_dry, out_dry, err_dry = self.run_env(world, dry_argv)
                self.assertEqual(rc_dry, 0, (out_dry, err_dry))
                self.assertTrue(body.is_file())
                self.assertEqual(body.read_bytes(), body_before)
                self.assertEqual(self._read_bytes(self._round_path(sid)), round_before)
                self.assertEqual(self._read_bytes(self._state_path(sid)), state_before)

                real_argv = (['clean', '--all', '--json']
                             if clean_mode == 'all'
                             else ['clean', '--ttl', '60', '--json'])
                rc_cl, out_cl, err_cl = self.run_env(world, real_argv)
                self.assertEqual(rc_cl, 0, (out_cl, err_cl))
                self.assertFalse(body.exists(), (clean_mode, out_cl))

                # Bodyless review records stay intact and queryable.
                self.assertTrue(os.path.isfile(self._round_path(sid)))
                self.assertTrue(os.path.isfile(self._state_path(sid)))
                self.assertNotIn(marker.encode(), self._read_bytes(self._round_path(sid)))
                self.assertNotIn(marker.encode(), self._read_bytes(self._state_path(sid)))
                rc_sh, out_sh, err_sh = self._review(world, sid, 'show', 'w1:p1')
                self.assertEqual(rc_sh, 0, (out_sh, err_sh))
                self.assertEqual(self._json_one(out_sh)['review_state'], 'accepted')

    def test_clean_removes_reworked_parent_private_body_and_keeps_pending_child(self):
        world = self.fresh()
        m1 = 'private-rework-parent-8811'
        m2 = 'private-rework-child-9922'
        s1, _h1, body1 = self._claim_private(world, m1)
        rc_rw, out_rw, err_rw = self._review(
            world, s1, 'rework', 'w1:p1', stdin_text=self._rework_json())
        self.assertEqual(rc_rw, 0, (out_rw, err_rw))
        s2 = self._json_one(out_rw)['new_shortid']

        self.assertEqual(self.deliver(world, s2, m2)[0], 0)
        rc_w2, out_w2, err_w2 = self.run_env(world, ['wait', 'w1:p3', s2, '--json'])
        self.assertEqual(rc_w2, 0, (out_w2, err_w2))
        body2 = self._private_body(self._json_one(out_w2)['result_handle'])
        self.assertTrue(body1.is_file())
        self.assertTrue(body2.is_file())

        b1_bytes = body1.read_bytes()
        b2_bytes = body2.read_bytes()
        rc_dry, out_dry, err_dry = self.run_env(
            world, ['clean', '--all', '--dry-run', '--json'])
        self.assertEqual(rc_dry, 0, (out_dry, err_dry))
        self.assertEqual(body1.read_bytes(), b1_bytes)
        self.assertEqual(body2.read_bytes(), b2_bytes)

        rc_cl, out_cl, err_cl = self.run_env(world, ['clean', '--all', '--json'])
        self.assertEqual(rc_cl, 0, (out_cl, err_cl))
        self.assertFalse(body1.exists(), 'reworked parent private body should be removed')
        self.assertTrue(body2.is_file(), 'pending_review child private body must remain')
        self.assertEqual(body2.read_bytes(), b2_bytes)

        rc_sh1, out_sh1, err_sh1 = self._review(world, s1, 'show', 'w1:p1')
        self.assertEqual(rc_sh1, 0, (out_sh1, err_sh1))
        self.assertEqual(self._json_one(out_sh1)['review_state'], 'rework_requested')
        self.assertNotIn(m1.encode(), self._read_bytes(self._round_path(s1, root_sid=s1)))

    def test_clean_removes_expired_unclaimed_private_task_and_body(self):
        for clean_mode in ('all', 'ttl'):
            with self.subTest(mode=clean_mode):
                world = self.fresh()
                sid = self.task(world)
                self.assertEqual(self.deliver(world, sid, 'private-expired-6611')[0], 0)
                tpath = self._task_path(sid)
                rec = self._read_json(tpath)
                body = self._private_body(rec['result_handle'])
                self.assertTrue(body.is_file())

                past = time.time() - 3600.0
                rec['expires_at'] = past
                rec['updated'] = past
                rec['done_at'] = past
                self._write_json_600(tpath, rec)
                os.utime(tpath, (past, past))
                os.utime(body, (past, past))

                t_bytes = self._read_bytes(tpath)
                b_bytes = body.read_bytes()
                dry_argv = (['clean', '--all', '--dry-run', '--json']
                            if clean_mode == 'all'
                            else ['clean', '--ttl', '60', '--dry-run', '--json'])
                rc_dry, out_dry, err_dry = self.run_env(world, dry_argv)
                self.assertEqual(rc_dry, 0, (out_dry, err_dry))
                self.assertEqual(self._read_bytes(tpath), t_bytes)
                self.assertEqual(body.read_bytes(), b_bytes)

                real_argv = (['clean', '--all', '--json']
                             if clean_mode == 'all'
                             else ['clean', '--ttl', '60', '--json'])
                rc_cl, out_cl, err_cl = self.run_env(world, real_argv)
                self.assertEqual(rc_cl, 0, (out_cl, err_cl))
                self.assertFalse(os.path.exists(tpath), (clean_mode, out_cl))
                self.assertFalse(body.exists(), (clean_mode, out_cl))
