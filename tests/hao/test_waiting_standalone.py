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
