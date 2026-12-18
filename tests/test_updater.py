"""Validate the public Client update boundary without touching a running app."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]
from nee_core.protocol import CoreError
from nee_client import updater

class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.exe=self.root/updater.EXE;self.exe.write_bytes(b'MZ'+b'client update fixture'*10)
        self.archive=self.root/'client.zip';updater.make_zip(self.exe,self.archive)
        self.manifest,_=updater.inspect_zip(self.archive)
    def tearDown(self):self.temp.cleanup()
    def rewrite(self,manifest,exe_name=None,content=None):
        with zipfile.ZipFile(self.archive,'w') as z:
            z.writestr('update.json',json.dumps(manifest))
            z.writestr(exe_name or updater.EXE,self.exe.read_bytes() if content is None else content)
    def test_generated_same_version_package_is_accepted_without_runtime_data(self):
        manifest,entry=updater.inspect_zip(self.archive)
        self.assertEqual(manifest['app'],'NeeLightChainClient');self.assertEqual(entry,'nee_light_cc.exe')
        with zipfile.ZipFile(self.archive) as z:self.assertEqual(set(z.namelist()),{'update.json','nee_light_cc.exe'})
    def test_admin_package_and_incompatible_core_are_rejected(self):
        for field,value in (('app','NeeLightChainNodeAdmin'),('core_release','bad')):
            m=copy.deepcopy(self.manifest);m[field]=value;self.rewrite(m)
            with self.assertRaises(CoreError):updater.inspect_zip(self.archive)
    def test_changed_executable_and_directory_escape_are_rejected(self):
        self.rewrite(self.manifest,content=b'MZ'+b'x'*(self.exe.stat().st_size-2))
        with self.assertRaises(CoreError):updater.inspect_zip(self.archive)
        self.rewrite(self.manifest,exe_name='../'+updater.EXE)
        with self.assertRaises(CoreError):updater.inspect_zip(self.archive)

if __name__=='__main__':unittest.main()
