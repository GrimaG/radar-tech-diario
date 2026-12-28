"""Testes reais com TARs construídos em diretório temporário."""
import io
import multiprocessing
import os
import tarfile
import safe_extract
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from safe_extract import RejectedArchive, unpack_data


def concurrent_worker(archive, target, barrier, queue):
    # Sincroniza processos independentes imediatamente antes da syscall real.
    real_publish = safe_extract._publish_noreplace
    def synchronized(stage, destination):
        barrier.wait(timeout=8)
        return real_publish(stage, destination)
    try:
        with patch('safe_extract._publish_noreplace', synchronized):
            unpack_data(archive, target)
        queue.put('published')
    except FileExistsError:
        queue.put('occupied')
    except BaseException as exc:
        queue.put(f'error: {exc!r}')


class TestArchiveGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tar = self.root / 'upload.tar'
        self.target = self.root / 'published'

    def make_tar(self, records):
        with tarfile.open(self.tar, 'w', format=tarfile.USTAR_FORMAT) as tf:
            for name, payload, kind in records:
                meta = tarfile.TarInfo(name)
                if kind == 'directory':
                    meta.type = tarfile.DIRTYPE
                    tf.addfile(meta)
                elif kind in ('symlink', 'hardlink'):
                    meta.type = tarfile.SYMTYPE if kind == 'symlink' else tarfile.LNKTYPE
                    meta.linkname = '../../secret'
                    tf.addfile(meta)
                else:
                    data = payload.encode()
                    meta.size = len(data)
                    tf.addfile(meta, io.BytesIO(data))

    def test_valid_atomic_tree(self):
        self.make_tar([('a/config.json', '{}', 'file'), ('b/readme.txt', 'hello', 'file')])
        self.assertEqual(unpack_data(self.tar, self.target), (2, 7))
        self.assertEqual((self.target / 'b/readme.txt').read_text(), 'hello')

    def test_reject_parent_escape_without_artifact(self):
        self.make_tar([('ok.txt', 'ok', 'file'), ('../escaped.txt', 'bad', 'file')])
        with self.assertRaises(RejectedArchive):
            unpack_data(self.tar, self.target)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.root.parent / 'escaped.txt').exists())

    def test_reject_absolute_and_symlink(self):
        for record in [('/tmp/escaped.txt', 'bad', 'file'), ('shortcut', '', 'symlink')]:
            with self.subTest(record=record):
                self.make_tar([record])
                with self.assertRaises(RejectedArchive):
                    unpack_data(self.tar, self.target)
                self.assertFalse(self.target.exists())

    def test_reject_duplicate_and_quota(self):
        for records, opts in [([('dup', 'a', 'file'), ('dup', 'b', 'file')], {}),
                              ([('big', '123456', 'file')], {'max_total_bytes': 4})]:
            with self.subTest(records=records):
                self.make_tar(records)
                with self.assertRaises(RejectedArchive):
                    unpack_data(self.tar, self.target, **opts)
                self.assertFalse(self.target.exists())

    def test_directory_member_quota(self):
        self.make_tar([('a', '', 'directory'), ('b', '', 'directory')])
        with self.assertRaises(RejectedArchive):
            unpack_data(self.tar, self.target, max_members=1)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.root.glob('.tar-stage-*')), [])

    def test_reject_hardlink(self):
        self.make_tar([('link', '', 'hardlink')])
        with self.assertRaises(RejectedArchive):
            unpack_data(self.tar, self.target)
        self.assertFalse(self.target.exists())

    def test_cleanup_after_fsync_failure(self):
        self.make_tar([('ok.txt', 'ok', 'file')])
        # Injeta falha após escrita real, antes da publicação.
        with patch('safe_extract.os.fsync', side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):
                unpack_data(self.tar, self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.root.glob('.tar-stage-*')), [])

    def test_never_overwrites_existing_tree(self):
        self.make_tar([('ok.txt', 'ok', 'file')])
        self.target.mkdir()
        (self.target / 'original.txt').write_text('preserve')
        with self.assertRaises(FileExistsError):
            unpack_data(self.tar, self.target)
        self.assertEqual((self.target / 'original.txt').read_text(), 'preserve')
        self.assertFalse((self.target / 'ok.txt').exists())


    def test_implicit_directories_and_ancestor_conflicts(self):
        cases = [
            ([('a/b/c.txt', 'x', 'file')], {'max_nodes': 2}),
            ([('a/b/c.txt', 'x', 'file')], {'max_depth': 2}),
            ([('a', 'x', 'file'), ('a/b', 'y', 'file')], {}),
            ([('a/b', 'y', 'file'), ('a', 'x', 'file')], {})
        ]
        for records, options in cases:
            with self.subTest(records=records, options=options):
                self.make_tar(records)
                with self.assertRaises(RejectedArchive):
                    unpack_data(self.tar, self.target, **options)
                self.assertFalse(self.target.exists())
                self.assertEqual(list(self.root.glob('.tar-stage-*')), [])

    def test_explicit_directory_after_implicit(self):
        self.make_tar([('a/file', 'ok', 'file'), ('a', '', 'directory')])
        self.assertEqual(unpack_data(self.tar, self.target, max_nodes=2), (1, 2))
        self.assertEqual((self.target / 'a/file').read_text(), 'ok')

    def test_archive_size_quota_and_compressed_format(self):
        self.make_tar([('ok.txt', 'data', 'file')])
        with self.assertRaises(RejectedArchive):
            unpack_data(self.tar, self.target, max_archive_bytes=512)
        with tarfile.open(self.tar, 'w:gz', format=tarfile.USTAR_FORMAT) as tf:
            meta = tarfile.TarInfo('ok.txt')
            meta.size = 2
            tf.addfile(meta, io.BytesIO(b'ok'))
        with self.assertRaises(RejectedArchive):
            unpack_data(self.tar, self.target)
        self.assertFalse(self.target.exists())

    def test_pax_and_special_type_rejected(self):
        with tarfile.open(self.tar, 'w', format=tarfile.PAX_FORMAT) as tf:
            meta = tarfile.TarInfo('a' * 150)
            tf.addfile(meta, io.BytesIO(b''))
        with self.assertRaises(RejectedArchive):
            unpack_data(self.tar, self.target)
        with tarfile.open(self.tar, 'w', format=tarfile.USTAR_FORMAT) as tf:
            meta = tarfile.TarInfo('pipe')
            meta.type = tarfile.FIFOTYPE
            tf.addfile(meta)
        with self.assertRaises(RejectedArchive):
            unpack_data(self.tar, self.target)
        self.assertFalse(self.target.exists())

    def test_truncation_bad_checksum_and_trailer(self):
        self.make_tar([('file', 'abc', 'file')])
        good = self.tar.read_bytes()
        corrupt = bytearray(good)
        corrupt[0] ^= 1
        for data in (good[:513], good[:1536], bytes(corrupt), good + bytes(511) + b'x'):
            with self.subTest(length=len(data)):
                self.tar.write_bytes(data)
                with self.assertRaises(RejectedArchive):
                    unpack_data(self.tar, self.target)
                self.assertFalse(self.target.exists())

    def test_snapshot_is_the_source_after_validation(self):
        self.make_tar([('file', 'original', 'file')])
        real_plan = safe_extract._plan
        def replace_original(*args, **kwargs):
            plan = real_plan(*args, **kwargs)
            self.make_tar([('file', 'modified', 'file')])
            return plan
        with patch('safe_extract._plan', replace_original):
            unpack_data(self.tar, self.target)
        self.assertEqual((self.target / 'file').read_text(), 'original')

    def test_two_processes_compete_for_empty_destination(self):
        self.make_tar([])  # rename comum pode substituir diretório vazio: este teste força a corrida.
        ctx = multiprocessing.get_context('spawn')
        barrier, queue = ctx.Barrier(2), ctx.Queue()
        processes = [ctx.Process(target=concurrent_worker,
                                 args=(self.tar, self.target, barrier, queue)) for _ in range(2)]
        try:
            for process in processes:
                process.start()
            for process in processes:
                process.join(12)
                self.assertEqual(process.exitcode, 0)
            self.assertCountEqual([queue.get(timeout=2), queue.get(timeout=2)],
                                  ['published', 'occupied'])
        finally:
            for process in processes:
                if process.is_alive():
                    process.terminate()
                    process.join()
            queue.close()
            queue.join_thread()
        self.assertTrue(self.target.is_dir())
        self.assertEqual(list(self.root.glob('.tar-stage-*')), [])


if __name__ == '__main__':
    unittest.main()
