"""Extrator restritivo para pacotes TAR de dados, sem seguir links do arquivo."""
from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath


class RejectedArchive(ValueError):
    """O arquivo viola a política de nomes, tipos ou quotas."""


def unpack_data(archive: Path, destination: Path, *, max_files=2000,
                max_total_bytes=128 * 1024 * 1024, max_members=4000) -> tuple[int, int]:
    """Valida todos os metadados antes de publicar uma árvore imutável.

    A aplicação é responsável por oferecer um diretório-pai privado e impedir
    concorrência entre processos para o mesmo destino final.
    """
    archive, destination = Path(archive), Path(destination)
    parent = destination.parent.resolve(strict=True)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not destination.name or destination.name in ('.', '..'):
        raise RejectedArchive('destino inválido')

    seen: set[str] = set()
    files, declared_bytes = 0, 0
    with tarfile.open(archive, 'r:*') as tf:
        members = []
        # Limita a enumeração antes de acumular todos os metadados.
        for member in tf:
            if len(members) >= max_members:
                raise RejectedArchive('quota de membros excedida')
            members.append(member)
            # Não aceitar nomes absolutos, .., nomes vazios ou tipos especiais.
            name = member.name.rstrip('/')
            path = PurePosixPath(name)
            if (not name or path.is_absolute() or '..' in path.parts
                    or any(p in ('', '.') for p in name.split('/'))
                    or member.size < 0
                    or not (member.isdir() or member.isfile())):
                raise RejectedArchive(f'membro não permitido: {member.name!r}')
            canonical = '/'.join(path.parts)
            if canonical in seen:
                raise RejectedArchive(f'nome duplicado: {canonical}')
            seen.add(canonical)
            if member.isfile():
                files += 1
                declared_bytes += member.size
                if files > max_files or declared_bytes > max_total_bytes:
                    raise RejectedArchive('quota excedida antes da extração')

        stage = Path(tempfile.mkdtemp(prefix='.tar-stage-', dir=parent))
        try:
            written = 0
            for member in members:
                target = stage.joinpath(*PurePosixPath(member.name).parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tf.extractfile(member)
                if source is None:
                    raise RejectedArchive('arquivo ilegível')
                # Exclusividade contra colisão com outro membro ou diretório.
                with source, target.open('xb') as output:
                    remaining = member.size
                    while remaining:
                        chunk = source.read(min(65536, remaining))
                        if not chunk:
                            raise RejectedArchive('arquivo truncado')
                        output.write(chunk)
                        remaining -= len(chunk)
                        written += len(chunk)
                        if written > max_total_bytes:
                            raise RejectedArchive('limite real excedido')
                    output.flush()
                    os.fsync(output.fileno())
            # Staging e destino no mesmo filesystem; trocar nome somente ao fim.
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(destination)
            os.rename(stage, destination)
            return files, written
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
