import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from nee_core.protocol import CoreError,public_hex
from nee_client import model
from nee_client.model import format_amount as amount

class ModelTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.patches=[patch.object(model,'BASE',self.root),patch.object(model.windows_crypto,'protect',side_effect=lambda r:b'encrypted-test:'+r),patch.object(model.windows_crypto,'unprotect',side_effect=lambda r:r[len(b'encrypted-test:'):])]
        for p in self.patches:p.start()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()
    def test_networks_have_separate_wallets_and_seed_restore(self):
        a=model.Wallet.create('test');b=model.Wallet.create('production')
        self.assertNotEqual(a.account,b.account)
        a.backed_up=True;a.save();self.assertEqual(model.Wallet.load('test').account,a.account)
        seed=a.seed();restored=model.Wallet.restore('test',seed)
        self.assertEqual(restored.account,a.account);self.assertTrue(restored.backed_up)
        self.assertEqual(model.Wallet.load('production').account,b.account)
        with self.assertRaises(CoreError):model.Wallet.restore('test',seed[:-1]+('0' if seed[-1]!='0' else '1'))
    def test_key_creation_does_not_overwrite_existing_key(self):
        a=model.Wallet.create('test')
        with self.assertRaises(CoreError):model.Wallet.create('test')
        self.assertEqual(model.Wallet.load('test').account,a.account)
    def test_settings_exclude_tokens_and_private_keys(self):
        value=model.defaults();value['token']='private-token';value['networks']['test']['private_key']='private-key'
        model.save_settings(value)
        self.assertNotIn('private-',(self.root/'settings.json').read_text(encoding='utf-8'))
    def test_wrong_network_chain_and_version_fail_before_registration(self):
        info={'environment':'test','chain_id':'test-chain','release':'0.8.0','required_client_version':'0.4.2','core_public_key':'a'*64,'genesis_hash':'b'*64,'wallet_scheme':model.WALLET_SCHEME,'address_scheme':model.ADDRESS_SCHEME,'derivation_path':model.DERIVATION_PATH,'recovery_words':24,'recovery_language':'english'}
        profile=model.defaults()['networks']['test']
        model.check_info(info,'test',profile)
        for changed,env,pin in ((info,'production',profile),({**info,'release':'99.0.0'},'test',profile),(info,'test',{**profile,'chain_id':'other'})):
            with self.assertRaises(CoreError):model.check_info(changed,env,pin)
    def test_https_and_loopback_rules(self):
        model.validate_url('https://core.example','production');model.validate_url('http://127.0.0.1:8180','test')
        for url,env in (('http://127.0.0.1:8180','production'),('http://example.com','test'),('https://user:pass@core.example','production')):
            with self.assertRaises(CoreError):model.validate_url(url,env)
    def test_integer_amount_formatting(self):
        self.assertEqual(amount('123456789',3),'123456.789');self.assertEqual(amount('102',0),'102')

@unittest.skipUnless(sys.platform=='win32','Windows DPAPI requires Windows')
class WindowsTests(unittest.TestCase):
    def test_real_wallet_dpapi_roundtrip(self):
        with tempfile.TemporaryDirectory() as d,patch.object(model,'BASE',Path(d)):
            wallet=model.Wallet.create('test')
            self.assertNotIn(wallet.key.private_bytes_raw().hex().encode(),model.wallet_path('test').read_bytes())
            self.assertEqual(model.Wallet.load('test').account,wallet.account)

if __name__=='__main__':unittest.main()
