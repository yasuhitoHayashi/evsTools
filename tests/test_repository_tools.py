import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts.restore_assets import restore


class AssetRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'source';self.root.mkdir()
        self.archive=Path(self.temp.name)/'assets.zip'

    def bundle(self, files, manifest_files=None):
        with zipfile.ZipFile(self.archive,'w') as z:
            for name,data in files.items():z.writestr('bundle/'+name,data)
        manifest=dict(bundles=[dict(prefix='bundle/',platform='test',
            sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest(),
            assets={k:hashlib.sha256(v).hexdigest() for k,v in (manifest_files or files).items()})])
        (self.root/'distribution-assets.json').write_text(json.dumps(manifest))

    def test_restores_only_declared_assets_and_preserves_settings(self):
        config=self.root/'bothView_HTML/config.yaml';config.parent.mkdir();config.write_text('keep settings')
        assets={'windows/wheels/test.whl':b'asset'}
        self.bundle(assets|{'bothView_HTML/config.yaml':b'never install'},assets)
        restore(self.root,self.archive)
        self.assertEqual((self.root/'windows/wheels/test.whl').read_bytes(),b'asset')
        self.assertEqual(config.read_text(),'keep settings')

    def test_unknown_zip_hash_is_rejected_before_any_write(self):
        self.bundle({'windows/wheels/test.whl':b'asset'})
        with self.archive.open('ab') as f:f.write(b'changed')
        with self.assertRaisesRegex(ValueError,'checksum mismatch'):restore(self.root,self.archive)
        self.assertFalse((self.root/'windows').exists())

    def test_one_bad_payload_prevents_all_installs(self):
        self.bundle({'windows/wheels/a.whl':b'good','windows/wheels/b.whl':b'bad'},
                    {'windows/wheels/a.whl':b'good','windows/wheels/b.whl':b'expected'})
        with self.assertRaisesRegex(ValueError,'checksum mismatch'):restore(self.root,self.archive)
        self.assertFalse((self.root/'windows').exists())

    def test_existing_different_asset_is_not_overwritten(self):
        self.bundle({'windows/wheels/test.whl':b'new'})
        target=self.root/'windows/wheels/test.whl';target.parent.mkdir(parents=True);target.write_bytes(b'existing')
        with self.assertRaisesRegex(ValueError,'Existing asset differs'):restore(self.root,self.archive)
        self.assertEqual(target.read_bytes(),b'existing')

    def test_path_traversal_and_undeclared_destination_are_rejected(self):
        for name in ['../outside','/absolute','windows/wheels/../../config.yaml','bothView_HTML/config.yaml']:
            self.bundle({name:b'bad'})
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'Unexpected asset path'):
                restore(self.root,self.archive)

    def test_mac_tool_is_executable_and_identical_assets_are_reusable(self):
        name='.openeb-local/tools/bin/micromamba';self.bundle({name:b'test executable'})
        restore(self.root,self.archive);restore(self.root,self.archive)
        self.assertTrue((self.root/name).stat().st_mode&0o111)

    def test_asset_symlink_cannot_escape_checkout(self):
        outside=Path(self.temp.name)/'outside';outside.mkdir()
        self.bundle({'windows/wheels/test.whl':b'asset'})
        (self.root/'windows').symlink_to(outside,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'escapes repository'):restore(self.root,self.archive)
        self.assertFalse((outside/'wheels').exists())


if __name__=='__main__':unittest.main()
