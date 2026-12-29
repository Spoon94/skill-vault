"""K4: waiting.py standalone module, explicit ctx dependencies, patch seams."""
import ast
import builtins
import os
import re
import sys
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
WAIT_PATH = os.path.join(HERE, "..", "..", "hao", "scripts", "waiting.py")
HAO_PATH = os.path.join(HERE, "..", "..", "hao", "scripts", "hao")


def _load_waiting():
    loader = SourceFileLoader("waiting_standalone", WAIT_PATH)
    mod = types.ModuleType(loader.name)
    loader.exec_module(mod)
    return mod


class TestWaitingStandalone(unittest.TestCase):
    def test_hao_has_no_exec_loading_and_waiting_takes_ctx(self):
        hao_src = open(HAO_PATH, encoding="utf-8").read()
        tree = ast.parse(hao_src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "exec")
            if isinstance(node, ast.Name):
                self.assertNotEqual(node.id, "_include_waiting")
        wtree = ast.parse(open(WAIT_PATH, encoding="utf-8").read())
        funcs = [n for n in wtree.body if isinstance(n, ast.FunctionDef)]
        self.assertTrue(funcs)
        for fn in funcs:
            self.assertTrue(fn.args.args, fn.name)
            self.assertEqual(fn.args.args[0].arg, "ctx", fn.name)

    def test_ast_no_unresolved_free_global_names(self):
        import symtable
        src = open(WAIT_PATH, encoding="utf-8").read()
        top = symtable.symtable(src, WAIT_PATH, "exec")
        defined = {n.get_name() for n in top.get_symbols()}
        stdlib = {"hashlib", "hmac", "json", "os", "re", "stat", "sys"}
        allowed = defined | stdlib | set(dir(builtins)) | {"ctx"}
        bad = []
        for child in top.get_children():
            if child.get_type() != "function":
                continue
            stack = [child]
            while stack:
                cur = stack.pop()
                for sym in cur.get_symbols():
                    if sym.is_global() and sym.get_name() not in allowed:
                        bad.append((child.get_name(), sym.get_name()))
                stack.extend(cur.get_children())
        self.assertEqual(bad, [])

    def test_standalone_load_and_pure_functions(self):
        mod = _load_waiting()
        class FakeCtx(SimpleNamespace):
            def set_global(self, name, value):
                setattr(self, name, value)
        fake = FakeCtx(time=SimpleNamespace(time=lambda: 5.0))
        self.assertEqual(mod._rejoin_split_token(
            fake, "HAO_DONE hao-abc12345-6789abcd"), "HAO_DONE hao-abc123456789abcd")
        self.assertTrue(mod._deadline_passed(fake, 5.0))
        self.assertFalse(mod._deadline_passed(fake, 6.0))
        self.assertEqual(mod._wait_common_check(fake, {"status": "done"})[0],
                         "done")
        self.assertEqual(
            mod._wait_common_check(fake, {"status": "running"}),
            (None, None))
        self.assertTrue(hasattr(mod, "_ReadGate"))

    def test_ctx_patch_run_herdr_and_time_sleep(self):
        ldr = SourceFileLoader("hao_waiting_patch", HAO_PATH)
        hao = types.ModuleType(ldr.name)
        ldr.exec_module(hao)
        calls = []

        def fake_herdr(args, machine=None):
            calls.append(list(args))
            return 0, '{"result":{"pane":{"revision":1}}}', ""

        with mock.patch.object(hao, "run_herdr", side_effect=fake_herdr), \
                mock.patch.object(hao.time, "sleep") as slept:
            self.assertTrue(hao._pane_quiet("w2:p9"))
        self.assertEqual(len(calls), 2)
        slept.assert_called_once_with(0.4)


    def test_ctx_set_global_keys_are_literal_allowlist(self):
        WAIT_ALLOWED = {
            "_CONFIRM_DEEP", "_DONE_RELOCATED_SKIP_TIDY", "_JSON_HANDLED",
            "_LAST_PANE_TEXT", "_LAST_PANE_VISIBLE", "_LEDGER_WARNED",
            "_POLICY_ERROR", "_WAIT_COMMITTED_RESULT", "_WAIT_DIAG",
            "_WAIT_GUARD_RC", "_WAIT_MISSING_DONE", "_WAIT_PANE",
            "_WAIT_READ_GUARD",
        }
        tree = ast.parse(open(WAIT_PATH, encoding="utf-8").read())
        seen = set()
        calls = 0
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "set_global"):
                calls += 1
                self.assertTrue(node.args, ast.dump(node))
                first = node.args[0]
                self.assertIsInstance(first, ast.Constant, ast.dump(node))
                self.assertIsInstance(first.value, str, ast.dump(node))
                seen.add(first.value)
        self.assertGreater(calls, 0)
        self.assertEqual(seen, WAIT_ALLOWED)

    def _load_hao(self):
        ldr = SourceFileLoader("hao_wait_ctx_test", HAO_PATH)
        mod = types.ModuleType(ldr.name)
        ldr.exec_module(mod)
        return mod

    def test_namespace_ctx_readonly_allowlist_and_isolation(self):
        ldr = SourceFileLoader("hao_wait_ctx_test", HAO_PATH)
        hao = types.ModuleType(ldr.name)
        ldr.exec_module(hao)
        ctx = hao._waiting_ctx()
        ctx2 = hao._waiting_ctx()
        self.assertIs(ctx, ctx2)
        self.assertIs(ctx.run_herdr, hao.run_herdr)
        self.assertIs(ctx["run_herdr"], hao.run_herdr)
        sentinel = object()
        with mock.patch.object(hao, "run_herdr", sentinel):
            self.assertIs(ctx.run_herdr, sentinel)
            self.assertIs(ctx["run_herdr"], sentinel)
        self.assertIs(ctx.run_herdr, hao.run_herdr)
        with self.assertRaises(AttributeError):
            ctx.run_herdr = sentinel
        with self.assertRaises(AttributeError):
            ctx._ns = {}
        with self.assertRaises(AttributeError):
            ctx.extra = 1
        with self.assertRaises(TypeError):
            ctx["run_herdr"] = sentinel
        for bad in ("run_herdr", "time", "_trust_gate", "anything"):
            with self.subTest(bad=bad):
                before = getattr(hao, bad, None)
                with self.assertRaises(AttributeError):
                    ctx.set_global(bad, sentinel)
                self.assertIs(getattr(hao, bad, None), before)
        old = getattr(hao, "_WAIT_DIAG", None)
        try:
            ctx.set_global("_WAIT_DIAG", "ctx-ok")
            self.assertEqual(hao._WAIT_DIAG, "ctx-ok")
            self.assertEqual(ctx._WAIT_DIAG, "ctx-ok")
            self.assertEqual(ctx["_WAIT_DIAG"], "ctx-ok")
        finally:
            hao._WAIT_DIAG = old
        ns1 = {"_WAIT_DIAG": "a"}
        ns2 = {"_WAIT_DIAG": "b"}
        c1 = hao._NamespaceCtx(ns1)
        c2 = hao._NamespaceCtx(ns2)
        c1.set_global("_WAIT_DIAG", "changed")
        self.assertEqual(ns1["_WAIT_DIAG"], "changed")
        self.assertEqual(ns2["_WAIT_DIAG"], "b")
        self.assertEqual(c2._WAIT_DIAG, "b")
        with self.assertRaises(AttributeError):
            c1.set_global("run_herdr", sentinel)
        self.assertNotIn("run_herdr", ns1)

    def test_ctx_dynamic_patch_after_ctx_creation(self):
        hao = self._load_hao()
        ctx = hao._waiting_ctx()
        sentinel = object()
        with mock.patch.object(hao, "time", sentinel):
            self.assertIs(ctx.time, sentinel)
            self.assertIs(ctx["time"], sentinel)
        self.assertIs(ctx.time, hao.time)

    def test_two_independent_ctx_do_not_share_state(self):
        mod = _load_waiting()
        class FakeCtx(SimpleNamespace):
            def set_global(self, name, value):
                setattr(self, name, value)
        ctx1 = FakeCtx(_LEDGER_WARNED=False, _WAIT_GUARD_RC=None,
                       _WAIT_READ_GUARD=None, sys=sys)
        ctx2 = FakeCtx(_LEDGER_WARNED=False, _WAIT_GUARD_RC=7,
                       _WAIT_READ_GUARD=None, sys=sys)
        mod._ledger_warn(ctx1, RuntimeError("x"))
        self.assertTrue(ctx1._LEDGER_WARNED)
        self.assertFalse(ctx2._LEDGER_WARNED)
        self.assertIsNone(mod._wait_read_guard_rc(ctx1))
        self.assertEqual(mod._wait_read_guard_rc(ctx2), 7)


if __name__ == "__main__":
    unittest.main()
