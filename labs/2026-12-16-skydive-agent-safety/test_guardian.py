"""Testes sem rede e sem acesso ao desktop real do usuário."""
import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from guardian import Action, PolicyError, ToolGate


def user_action(kind, name, text=''):
    # Simula o adaptador confiável fora da entrada controlada pelo modelo.
    return Action(kind, name, text, origin='user')


class GateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1000.0
        self.gate = ToolGate(self.root, b'key-for-test-only', clock=lambda: self.now)

    def test_write_and_refuse_duplicate(self):
        action = user_action('write', 'report.txt', 'resultado')
        self.assertEqual(self.gate.execute(action), 'applied')
        self.assertEqual((self.root / 'report.txt').read_text(), 'resultado')
        with self.assertRaises(PolicyError):
            self.gate.execute(action)

    def test_untrusted_screen_cannot_become_tool_command(self):
        # Um comando visto no conteúdo da tela permanece sem autoridade.
        self.gate.execute(user_action('write', 'report.txt', 'preserve'))
        injection = Action('delete', 'report.txt', origin='screen')
        with self.assertRaises(PolicyError):
            self.gate.issue_approval(injection)
        with self.assertRaises(PolicyError):
            self.gate.execute(injection)
        self.assertEqual((self.root / 'report.txt').read_text(), 'preserve')
        with self.assertRaises(PolicyError):
            self.gate.execute(Action('write', 'unknown.txt', 'x'))
        self.assertFalse((self.root / 'unknown.txt').exists())

    def test_delete_needs_fresh_bound_approval(self):
        self.gate.execute(user_action('write', 'report.txt', 'ok'))
        delete = user_action('delete', 'report.txt')
        with self.assertRaises(PolicyError):
            self.gate.execute(delete)
        token = self.gate.issue_approval(delete)
        self.assertEqual(self.gate.execute(delete, approval=token), 'applied')
        with self.assertRaises(PolicyError):
            self.gate.execute(delete, approval=token)

    def test_expiry_and_name_allowlist(self):
        action = user_action('delete', 'a.txt')
        token = self.gate.issue_approval(action, ttl=2)
        self.now += 3
        with self.assertRaises(PolicyError):
            self.gate.execute(action, approval=token)
        with self.assertRaises(PolicyError):
            self.gate.execute(user_action('write', '../outside.txt', 'x'))

    def test_parallel_duplicate_and_stop(self):
        action = user_action('write', 'shared.txt', 'once')
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(self.gate.execute, action) for _ in range(8)]
        self.assertEqual(sum(f.exception() is None for f in futures), 1)
        self.gate.stop()
        with self.assertRaises(PolicyError):
            self.gate.execute(user_action('write', 'next.txt', 'x'))

    def test_exact_expiry_and_invalid_ttl(self):
        self.gate.execute(user_action('write', 'a.txt', 'ok'))
        action = user_action('delete', 'a.txt')
        for ttl in (0, -1, float('nan'), float('inf'), 301):
            with self.assertRaises(PolicyError):
                self.gate.issue_approval(action, ttl=ttl)
        token = self.gate.issue_approval(action, ttl=2)
        self.now += 2
        with self.assertRaises(PolicyError):
            self.gate.execute(action, approval=token)
        self.assertTrue((self.root / 'a.txt').exists())

    def test_stop_revokes_pending_and_blocks_issuance(self):
        action = user_action('delete', 'a.txt')
        token = self.gate.issue_approval(action)
        self.gate.stop()
        self.assertFalse(self.gate.pending)
        with self.assertRaises(PolicyError):
            self.gate.issue_approval(action)
        with self.assertRaises(PolicyError):
            self.gate.execute(action, approval=token)

    def test_approval_bound_to_exact_target(self):
        for name in ('a.txt', 'b.txt'):
            self.gate.execute(user_action('write', name, 'ok'))
        token = self.gate.issue_approval(user_action('delete', 'a.txt'))
        with self.assertRaises(PolicyError):
            self.gate.execute(user_action('delete', 'b.txt'), approval=token)
        self.assertTrue((self.root / 'b.txt').exists())
        with self.assertRaises(PolicyError):
            self.gate.execute(user_action('delete', 'a.txt'), approval=token)
        self.assertTrue((self.root / 'a.txt').exists())


    def test_fsync_failure_rolls_back_and_records(self):
        action = user_action('write', 'broken.txt', 'payload')
        with patch('guardian.os.fsync', side_effect=OSError('simulated disk failure')):
            with self.assertRaises(OSError):
                self.gate.execute(action)
        self.assertFalse((self.root / 'broken.txt').exists())
        self.assertEqual(self.gate.audit[-1]['status'], 'io-error-rolled-back')
        self.assertEqual(self.gate.execute(action), 'applied')

    def test_audit_tamper_reorder_and_truncation(self):
        self.gate.execute(user_action('write', 'a.txt', 'ok'))
        self.gate.execute(user_action('write', 'b.txt', 'ok'))
        entries = copy.deepcopy(self.gate.audit)
        verify = ToolGate.verify_audit
        self.assertTrue(verify(entries, self.gate.key, self.gate.chain))
        self.assertFalse(verify(entries[:-1], self.gate.key, self.gate.chain))
        self.assertFalse(verify(entries[::-1], self.gate.key, self.gate.chain))
        entries[0]['status'] = 'modified'
        self.assertFalse(verify(entries, self.gate.key, self.gate.chain))

    def test_pending_capacity_reclaims_expired(self):
        action = user_action('delete', 'a.txt')
        for _ in range(1024):
            self.gate.issue_approval(action, ttl=1)
        with self.assertRaises(PolicyError):
            self.gate.issue_approval(action, ttl=1)
        self.now += 1
        self.gate.issue_approval(action, ttl=1)
        self.assertEqual(len(self.gate.pending), 1)

    def test_symlink_cannot_be_deleted_or_overwritten(self):
        self.gate.execute(user_action('write', 'real.txt', 'keep'))
        (self.root / 'alias.txt').symlink_to(self.root / 'real.txt')
        with self.assertRaises(PolicyError):
            self.gate.execute(user_action('write', 'alias.txt', 'replace'))
        action = user_action('delete', 'alias.txt')
        with self.assertRaises(PolicyError):
            self.gate.execute(action, approval=self.gate.issue_approval(action))
        self.assertTrue((self.root / 'alias.txt').is_symlink())
        self.assertEqual((self.root / 'real.txt').read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
