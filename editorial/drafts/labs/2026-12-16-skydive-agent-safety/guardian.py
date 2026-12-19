"""Policy enforcement local para testar segurança de ferramentas de agentes.

É uma arquitetura didática independente; não implementa o produto Skydive.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Action:
    kind: str
    name: str
    text: str = ''
    origin: str = 'unknown'  # Sem autoridade por omissão; somente o host atribui user.


class PolicyError(PermissionError):
    pass


class ToolGate:
    def __init__(self, workspace: Path, key: bytes, *, clock=time.monotonic):
        self.workspace = Path(workspace).resolve(strict=True)
        self.key, self.clock = key, clock
        self.lock = threading.RLock()
        self.pending: dict[str, tuple[str, float]] = {}
        self.audit: list[dict] = []
        self.chain = '0' * 64
        self.stopped = False

    def _identity(self, action: Action) -> str:
        # Um token vale apenas para o conteúdo e a ação exata aprovados.
        data = [action.kind, action.name, action.text, action.origin]
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()

    def _record(self, action: Action, status: str) -> None:
        # Encadeamento autenticado detecta alteração de registros do laboratório.
        entry = {'kind': action.kind, 'name': action.name, 'status': status,
                 'timestamp': self.clock(), 'previous': self.chain}
        payload = json.dumps(entry, sort_keys=True).encode()
        self.chain = hmac.new(self.key, payload, hashlib.sha256).hexdigest()
        entry['mac'] = self.chain
        self.audit.append(entry)

    @staticmethod
    def verify_audit(entries: list[dict], key: bytes, expected_head: str) -> bool:
        """Verifica integridade e ordem contra uma cabeça previamente confiável."""
        previous = '0' * 64
        for entry in entries:
            payload = {k: v for k, v in entry.items() if k != 'mac'}
            if payload.get('previous') != previous:
                return False
            computed = hmac.new(key, json.dumps(payload, sort_keys=True).encode(),
                                hashlib.sha256).hexdigest()
            mac = entry.get('mac')
            if not isinstance(mac, str) or not hmac.compare_digest(computed, mac):
                return False
            previous = computed
        return hmac.compare_digest(previous, expected_head)

    def issue_approval(self, action: Action, *, ttl=30) -> str:
        if action.origin != 'user' or action.kind != 'delete':
            raise PolicyError('aprovação só para delete solicitado pelo usuário')
        with self.lock:
            # Stop revoga a emissão; TTL usa relógio monotônico e limite explícito.
            if self.stopped or not math.isfinite(ttl) or not 0 < ttl <= 300:
                raise PolicyError('stop ou TTL inválido')
            now = self.clock()
            self.pending = {k: v for k, v in self.pending.items() if v[1] > now}
            if len(self.pending) >= 1024:
                raise PolicyError('limite de aprovações pendentes')
            token = secrets.token_urlsafe(24)
            self.pending[token] = (self._identity(action), now + ttl)
            return token

    def execute(self, action: Action, *, approval: str | None = None) -> str:
        with self.lock:
            # Dados de tela, e-mail ou arquivo nunca adquirem autoridade de user.
            if self.stopped or action.origin != 'user':
                self._record(action, 'blocked-origin-or-stop')
                raise PolicyError('origem sem autorização ou execução interrompida')
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.txt', action.name):
                self._record(action, 'blocked-name')
                raise PolicyError('nome fora da allowlist')
            if action.kind not in {'write', 'delete'} or len(action.text.encode()) > 8192:
                self._record(action, 'blocked-operation')
                raise PolicyError('operação não autorizada ou payload grande')
            if action.kind == 'delete':
                # Confirmação vinculada a uma única ação, com TTL e consumo único.
                data = self.pending.pop(approval, None) if approval else None
                if not data or data[0] != self._identity(action) or self.clock() >= data[1]:
                    self._record(action, 'blocked-approval')
                    raise PolicyError('aprovação inválida, expirada ou reutilizada')
            target = self.workspace / action.name
            if action.kind == 'write':
                # O_EXCL impede overwrite; O_NOFOLLOW reduz risco de symlink.
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
                flags |= getattr(os, 'O_NOFOLLOW', 0)
                try:
                    fd = os.open(target, flags, 0o600)
                except FileExistsError:
                    self._record(action, 'blocked-existing')
                    raise PolicyError('arquivo já existe') from None
                except OSError:
                    self._record(action, 'io-error')
                    raise
                try:
                    # O arquivo foi criado exclusivamente por nós; em erro, tente removê-lo.
                    with os.fdopen(fd, 'w', encoding='utf-8') as file:
                        file.write(action.text)
                        file.flush()
                        os.fsync(file.fileno())
                except OSError:
                    try:
                        target.unlink()
                    except OSError:
                        self._record(action, 'io-error-cleanup-failed')
                    else:
                        self._record(action, 'io-error-rolled-back')
                    raise
            else:
                # Não permitir apagar symlink, mesmo após aprovação.
                if target.is_symlink() or not target.is_file():
                    self._record(action, 'blocked-target')
                    raise PolicyError('destino ausente ou não regular')
                try:
                    target.unlink()
                except OSError:
                    self._record(action, 'io-error')
                    raise
            self._record(action, 'applied')
            return 'applied'

    def stop(self) -> None:
        with self.lock:
            self.stopped = True
            self.pending.clear()
