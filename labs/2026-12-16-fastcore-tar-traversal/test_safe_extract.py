"""Testes reais com TARs construídos em diretório temporário."""
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from safe_extract import RejectedArchive, unpack_data


class TestArchiveGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tar = self.root / 'upload.tar'
        self.target = self.root / 'published'

    def make_tar(self, records):
        with tarfile.open(self.tar, 'w') as tf:
            for name, payload, kind in records:
                meta = tarfile.TarInfo(name)
                if kind == 'symlink':
                    meta.type = tarfile.SYMTYPE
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

    def test_never_overwrites_existing_tree(self):
        self.make_tar([('ok.txt', 'ok', 'file')])
        self.target.mkdir()
        with self.assertRaises(FileExistsError):
            unpack_data(self.tar, self.target)


if __name__ == '__main__':
    unittest.main()
