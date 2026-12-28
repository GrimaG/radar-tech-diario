"""Intake restritivo de USTAR sem compressão em Linux; não é patch do fastcore."""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import stat
import tarfile
import tempfile
from pathlib import Path

BLOCK = 512
CHUNK = 65536
ZERO = bytes(BLOCK)


class RejectedArchive(ValueError):
    """O arquivo viola a política de formato, nomes, tipos ou quotas."""


def _publish_noreplace(stage: Path, destination: Path) -> None:
    # A syscall decide existência e publicação juntas; nunca recorrer a rename comum.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise OSError('renameat2 indisponível; publicação recusada')
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(stage), -100, os.fsencode(destination), 1) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno), str(destination))


def _snapshot(archive: Path, spool, limit: int) -> int:
    # Evita links, FIFOs e devices; captura bytes em arquivo privado com teto de disco.
    fd = os.open(archive, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise RejectedArchive('entrada não regular')
        total = 0
        while True:
            chunk = source.read(min(CHUNK, limit - total + 1))
            if not chunk:
                return total
            total += len(chunk)
            if total > limit:
                raise RejectedArchive('quota de bytes do TAR excedida')
            spool.write(chunk)


def _plan(spool, length: int, *, max_files: int, max_total_bytes: int,
          max_members: int, max_nodes: int, max_depth: int):
    """Valida registros USTAR antes de materializar caminhos; sem PAX/GNU/sparse."""
    seen, nodes, plan = set(), {}, []
    files = declared_bytes = offset = 0
    while offset + BLOCK <= length:
        spool.seek(offset)
        header = spool.read(BLOCK)
        if header == ZERO:
            # Dois blocos nulos encerram o arquivo; padding restante também deve ser nulo.
            if length - offset < 2 * BLOCK or length % BLOCK:
                raise RejectedArchive('terminador TAR inválido')
            while chunk := spool.read(CHUNK):
                if any(chunk):
                    raise RejectedArchive('dados após terminador TAR')
            return plan, files
        # Só cabeçalho POSIX USTAR básico: não expandir extensões controladas pelo upload.
        if header[257:265] != b'ustar\x0000':
            raise RejectedArchive('somente USTAR sem compressão')
        try:
            member = tarfile.TarInfo.frombuf(header, 'ascii', 'strict')
        except (tarfile.HeaderError, UnicodeError, ValueError) as exc:
            raise RejectedArchive('cabeçalho TAR inválido') from exc
        if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE):
            raise RejectedArchive('tipo ou extensão TAR não permitido')
        if member.size < 0 or (member.isdir() and member.size != 0):
            raise RejectedArchive('tamanho inválido')
        parts = tuple(member.name.rstrip('/').split('/'))
        if (len(parts) > max_depth or any(not re.fullmatch(
                r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', part) for part in parts)):
            raise RejectedArchive('nome ou profundidade não permitidos')
        if parts in seen or len(seen) >= max_members:
            raise RejectedArchive('duplicata ou quota de membros excedida')
        seen.add(parts)
        # Limita também diretórios implícitos; detecta conflito arquivo/pasta em ambas as ordens.
        for i in range(1, len(parts) + 1):
            prefix = parts[:i]
            kind = 'dir' if i < len(parts) or member.isdir() else 'file'
            if prefix in nodes and nodes[prefix] != kind:
                raise RejectedArchive('conflito entre arquivo e diretório')
            if prefix not in nodes:
                if len(nodes) >= max_nodes:
                    raise RejectedArchive('quota de nós da árvore excedida')
                nodes[prefix] = kind
        start = offset + BLOCK
        end = start + ((member.size + BLOCK - 1) // BLOCK) * BLOCK
        if end > length:
            raise RejectedArchive('conteúdo TAR truncado')
        if member.isfile():
            files += 1
            declared_bytes += member.size
            if files > max_files or declared_bytes > max_total_bytes:
                raise RejectedArchive('quota de arquivos ou bytes excedida')
        plan.append((parts, member.isdir(), start, member.size))
        offset = end
    raise RejectedArchive('terminador TAR ausente')


def unpack_data(archive: Path, destination: Path, *, max_files=2000,
                max_total_bytes=128 * 1024 * 1024, max_members=4000,
                max_nodes=6000, max_depth=16,
                max_archive_bytes=160 * 1024 * 1024) -> tuple[int, int]:
    """Publicação atômica sem overwrite; requer Linux e diretório-pai privado.

    O produtor deve entregar upload completo. O snapshot privado fixa os bytes
    validados e copiados, mas não prova consistência do upload durante sua captura.
    """
    limits = (max_files, max_total_bytes, max_members, max_nodes, max_depth, max_archive_bytes)
    if any(type(n) is not int or n < 0 for n in limits):
        raise ValueError('quotas devem ser inteiros não negativos')
    archive, destination = Path(archive), Path(destination)
    if not destination.name or destination.name in ('.', '..'):
        raise RejectedArchive('destino inválido')
    parent = destination.parent.resolve(strict=True)
    destination = parent / destination.name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with tempfile.TemporaryFile(dir=parent) as spool:
        length = _snapshot(archive, spool, max_archive_bytes)
        plan, files = _plan(spool, length, max_files=max_files,
                            max_total_bytes=max_total_bytes, max_members=max_members,
                            max_nodes=max_nodes, max_depth=max_depth)
        stage = Path(tempfile.mkdtemp(prefix='.tar-stage-', dir=parent))
        try:
            written = 0
            for parts, is_dir, start, size in plan:
                target = stage.joinpath(*parts)
                if is_dir:
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                spool.seek(start)
                # O plano validado referencia somente offsets no snapshot privado.
                with target.open('xb') as output:
                    remaining = size
                    while remaining:
                        chunk = spool.read(min(CHUNK, remaining))
                        if not chunk:
                            raise RejectedArchive('snapshot truncado')
                        output.write(chunk)
                        remaining -= len(chunk)
                        written += len(chunk)
                        if written > max_total_bytes:
                            raise RejectedArchive('limite real excedido')
                    output.flush()
                    os.fsync(output.fileno())
            _publish_noreplace(stage, destination)
            return files, written
        except BaseException as exc:
            # Não esconder falha de limpeza; preservar o erro original e identificar resíduo.
            try:
                shutil.rmtree(stage)
            except OSError as cleanup:
                exc.add_note(f'cleanup incompleto em {stage}: {cleanup}')
            raise
