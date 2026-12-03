"""Downloader integrity regressions; never changes preserved or player files."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('mirror',ROOT/'scripts/mirror-official.py')
mirror=importlib.util.module_from_spec(spec);spec.loader.exec_module(mirror)


class AssetMirror(unittest.TestCase):
    def setUp(self):
        (ROOT/'var').mkdir(exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(prefix='asset-qa-',dir=ROOT/'var')
        self.folder=Path(self.temporary.name).resolve()
        def cleanup():
            assert self.folder.is_relative_to((ROOT/'var').resolve())
            self.temporary.cleanup()
        self.addCleanup(cleanup)

    def test_traversal_and_external_paths_rejected(self):
        for path in ('../outside.png','/outside.png','C:/outside.png','https://example.com/a.png','%2e%2e/a.png','x\\a.png'):
            with self.subTest(path=path),self.assertRaises(ValueError):mirror.acquire(path,self.folder,None)

    def test_html_success_response_cannot_replace_existing_image(self):
        target=self.folder/'image.png';target.write_bytes(b'original-corrupted-file')
        def html_download(args,**kwargs):
            Path(args[-1]).write_bytes(b'<!DOCTYPE html><html>not an image</html>')
            return subprocess.CompletedProcess(args,0)
        with patch.object(mirror.subprocess,'run',side_effect=html_download):
            with self.assertRaises(OSError):mirror.acquire('image.png',self.folder,None)
        self.assertEqual(target.read_bytes(),b'original-corrupted-file')
        self.assertEqual(list(self.folder.glob('*.part')),[])

    def test_network_failure_does_not_publish_partial_file(self):
        def broken_download(args,**kwargs):
            Path(args[-1]).write_bytes(b'partial')
            return subprocess.CompletedProcess(args,28)
        with patch.object(mirror.subprocess,'run',side_effect=broken_download):
            with self.assertRaises(ValueError):mirror.acquire('image.png',self.folder,None)
        self.assertFalse((self.folder/'image.png').exists())
        self.assertEqual(list(self.folder.glob('*.part')),[])

    def test_empty_known_binary_and_immutable_hash_contract(self):
        empty=mirror.record(b'')
        self.assertEqual(mirror.validate('walls.bin',b'',empty),empty)
        with self.assertRaises(ValueError):mirror.validate('image.png',b'',empty)
        data=(ROOT/'client/assets/runitems/p_hp.png').read_bytes()
        with self.assertRaises(ValueError):mirror.validate('image.png',data,empty)
        self.assertEqual(mirror.validate('image.png',data),mirror.record(data))


if __name__=='__main__':unittest.main(verbosity=2,failfast=True)
