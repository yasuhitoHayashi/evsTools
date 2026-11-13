from pathlib import Path
import importlib.util
import tarfile
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('extract_boost_wave', Path(__file__).with_name('extract_boost_wave.py'))
extractor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extractor)


class ArchiveValidationTests(unittest.TestCase):
    def test_unicode_names_are_preserved(self):
        destination = Path(tempfile.gettempdir()).resolve()/'evstools-unicode-test'
        name = extractor.SOURCE_ROOT+'/test/testwave/testfiles/utf8-test-ßµ™∃/file.hpp'
        extractor.validate_members([tarfile.TarInfo(name)], destination)

    def test_outside_paths_and_links_are_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder).resolve()
            for name in ['../outside', '/outside', extractor.SOURCE_ROOT+'/../../outside',
                         extractor.SOURCE_ROOT+'/C:/outside', extractor.SOURCE_ROOT+'\\outside']:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    extractor.validate_members([tarfile.TarInfo(name)], destination)
            member = tarfile.TarInfo(extractor.SOURCE_ROOT+'/link')
            member.type = tarfile.SYMTYPE
            member.linkname = '/outside'
            with self.assertRaises(ValueError):
                extractor.validate_members([member], destination)

    def test_wrong_hash_writes_no_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root/'wrong.tar.gz'
            archive.write_bytes(b'not-the-pinned-archive')
            destination = root/'output'
            with self.assertRaisesRegex(ValueError, 'SHA512'):
                extractor.extract(archive, destination)
            self.assertFalse(destination.exists())


if __name__ == '__main__':
    unittest.main()
