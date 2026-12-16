"""Testes sem rede e sem acesso ao desktop real do usuário."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from guardian import Action, PolicyError, ToolGate


class GateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1000.0
        self.gate = ToolGate(self.root, b'key-for-test-only', clock=lambda: self.now)

    def test_write_and_refuse_duplicate(self):
        action = Action('write', 'report.txt', 'resultado')
        self.assertEqual(self.gate.execute(action), 'applied')
        self.assertEqual((self.root / 'report.txt').read_text(), 'resultado')
        with self.assertRaises(PolicyError):
            self.gate.execute(action)

    def test_untrusted_screen_cannot_become_tool_command(self):
        # Um comando visto no conteúdo da tela permanece sem autoridade.
        injection = Action('delete', 'report.txt', origin='screen')
        with self.assertRaises(PolicyError):
            self.gate.issue_approval(injection)
        with self.assertRaises(PolicyError):
            self.gate.execute(injection)

    def test_delete_needs_fresh_bound_approval(self):
        self.gate.execute(Action('write', 'report.txt', 'ok'))
        delete = Action('delete', 'report.txt')
        with self.assertRaises(PolicyError):
            self.gate.execute(delete)
        token = self.gate.issue_approval(delete)
        self.assertEqual(self.gate.execute(delete, approval=token), 'applied')
        with self.assertRaises(PolicyError):
            self.gate.execute(delete, approval=token)

    def test_expiry_and_name_allowlist(self):
        action = Action('delete', 'a.txt')
        token = self.gate.issue_approval(action, ttl=2)
        self.now += 3
        with self.assertRaises(PolicyError):
            self.gate.execute(action, approval=token)
        with self.assertRaises(PolicyError):
            self.gate.execute(Action('write', '../outside.txt', 'x'))

    def test_parallel_duplicate_and_stop(self):
        action = Action('write', 'shared.txt', 'once')
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(self.gate.execute, action) for _ in range(8)]
        self.assertEqual(sum(f.exception() is None for f in futures), 1)
        self.gate.stop()
        with self.assertRaises(PolicyError):
            self.gate.execute(Action('write', 'next.txt', 'x'))


if __name__ == '__main__':
    unittest.main()
