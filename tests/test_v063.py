import copy,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from PySide6.QtWidgets import QLabel,QPushButton,QLineEdit,QFileDialog
from nee_core.protocol import CoreError
from nee_client import model,polygon_wallet as vault,solana_wallet
from nee_client.polygon_ui import PolygonWalletDialog
from nee_client.account_state import polygon_metadata
from nee_client.widgets import Amount,ExternalCard
from nee_client.external import Reader
import test_native_client as native
PHRASE='abandon '*11+'about'
ADDRESSES=['0x9858EfFD232B4033E47d90003D41EC34EcaEda94','0x6Fac4D18c912343BF86fa7049364Dd4E424Ab9C0','0xb6716976A3ebe8D39aCEB04372f22Ff8e6802D7A','0xF3f50213C1d2e255e4B2bAD430F8A38EEF8D718E','0x51cA8ff9f1C0a99f88E86B8112eA3237F55374cA']
def rpc_reply(request):
 q=json.loads(request.content);result={'eth_chainId':'0x89','eth_blockNumber':'0x1234','eth_getBalance':'0x0'}.get(q['method'])
 if q['method']=='eth_call':result='0x12' if q['params'][0]['data']=='0x313ce567' else '0x0'
 return httpx.Response(200,json={'jsonrpc':'2.0','id':1,'result':result})
class PolygonKeysTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=patch.object(model,'BASE',Path(self.tmp.name));self.base.start();self.protect=patch.object(vault.windows_crypto,'protect',side_effect=lambda b:b'TEST-DPAPI'+b);self.unprotect=patch.object(vault.windows_crypto,'unprotect',side_effect=lambda b:b[10:]);self.protect.start();self.unprotect.start()
 def tearDown(self):self.unprotect.stop();self.protect.stop();self.base.stop();self.tmp.cleanup()
 def test_known_evm_keys_and_five_bip44_addresses(self):
  value=vault.from_seed(PHRASE);self.assertEqual(vault.public_accounts(value),ADDRESSES);self.assertEqual(value['private'],'1ab42cc412b618bdea3a599e3c9bae199ebf030895b039e9db1e30dafb12b727')
  self.assertEqual(vault.from_private('0x'+'0'*63+'1')['address'],'0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf');self.assertEqual(vault.public_accounts(vault.from_private(value['private'])),[ADDRESSES[0]])
  for i,a in enumerate(ADDRESSES):self.assertEqual(vault.from_seed(PHRASE,i)['address'],a)
  for i in (-1,5,True):
   with self.assertRaises(CoreError):vault.from_seed(PHRASE,i)
 def test_checksum_normalization_generation_and_invalid_keys(self):
  for a in ['0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed','0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359','0xdbF03B407c01E7cD3CBea99509d93f8DDDC8C6FB']:self.assertEqual(vault.checksum_address(bytes.fromhex(a[2:])),a)
  self.assertEqual(vault.from_seed('\n'.join(f'{i+1:02d}. {w.upper()}' for i,w in enumerate(PHRASE.split()))),vault.from_seed(PHRASE))
  with patch('httpx.Client',side_effect=AssertionError('No network')):generated=vault.generate();self.assertEqual(len(generated['mnemonic'].split()),24);vault.validate(generated)
  for text in ('0'*64,hex(vault.ORDER),'1'*63,'1'*65,'g'*64,'[1,2,3]'):
   with self.assertRaises(CoreError):vault.from_private(text)
 def test_vault_portability_authentication_and_chain_separation(self):
  value=vault.from_seed(PHRASE);vault.save(value,'secret-password');self.assertEqual(vault.unlock('secret-password'),value);raw=vault.path().read_bytes();self.assertNotIn(value['private'].encode(),raw);self.assertNotIn(PHRASE.encode(),raw)
  backup=model.BASE/'copy.polwallet';vault.export_backup(backup,'secret-password');self.assertEqual(vault.read_backup(backup,'secret-password'),value);self.assertNotIn(b'TEST-DPAPI',backup.read_bytes());self.assertIn('保存済み',vault.backup_summary())
  for fn in [lambda:vault.unlock('wrong-password'),lambda:vault.save(value,'secret-password'),lambda:vault.export_backup(backup,'secret-password'),lambda:solana_wallet.read_backup(backup,'secret-password'),lambda:solana_wallet.open_sealed(vault.seal(value,'secret-password'),'secret-password')]:
   with self.assertRaises(CoreError):fn()
  blob=bytearray(backup.read_bytes());blob[-1]^=1;backup.write_bytes(blob)
  with self.assertRaises(CoreError):vault.read_backup(backup,'secret-password')
  for field,changed in [('chain','solana'),('path',"m/44'/60'/0'/0/1"),('address',ADDRESSES[1]),('format',True)]:
   with self.assertRaises(CoreError):vault.validate({**value,field:changed})
 def test_settings_sanitize_and_migrate_only_old_default_rpc(self):
  value=vault.from_seed(PHRASE);vault.save(value,'secret-password');s=model.defaults();s['external']['polygon'].update(address=ADDRESSES[0],accounts=ADDRESSES,selected_account=2,key_id=vault.fingerprint(),private=value['private'],mnemonic=PHRASE,rpc='https://polygon-rpc.com/');model.save_settings(s);loaded=model.load_settings()
  self.assertEqual(polygon_metadata(loaded['external']['polygon']),ADDRESSES);self.assertEqual(loaded['external']['polygon']['selected_account'],2);self.assertEqual(loaded['external']['polygon']['rpc'],'https://polygon-bor-rpc.publicnode.com');text=(model.BASE/'settings.json').read_text(encoding='utf-8');self.assertNotIn(PHRASE,text);self.assertNotIn(value['private'],text)
  s['external']['polygon']['rpc']='https://rpc.example';model.save_settings(s);self.assertEqual(model.load_settings()['external']['polygon']['rpc'],'https://rpc.example')
class PolygonGuiTests(unittest.TestCase):
 setUpClass=classmethod(native.NativeTests.setUpClass.__func__);wait=native.NativeTests.wait;invoke=native.NativeTests.invoke
 def setUp(self):native.NativeTests.setUp(self);self.dialogs=[]
 def tearDown(self):
  from shiboken6 import isValid
  for d in self.dialogs:
   if isValid(d):d.close()
  native.NativeTests.tearDown(self)
 def dialog(self):
  d=PolygonWalletDialog(self.w);self.dialogs.append(d);return d
 def confirm(self,d):
  d.checked.setChecked(True)
  for f,i in zip(d.answers,d.indices):f.setText(d.pending['mnemonic'].split()[i])
 def setup_pol(self):
  value=vault.from_seed(PHRASE);vault.save(value,'secret-password');d=self.dialog();d.unlock_password.setText('secret-password');d.unlock();self.app.processEvents();return value,d
 def test_password_seed_backup_cancel_retry(self):
  d=self.dialog();d.start('new');d.password.setText('short');d.confirm.setText('short');d.password_next();self.assertEqual(d.stage,'password');d.password.setText('secret-password');d.confirm.setText('secret-password');d.password_next();self.assertEqual(d.stage,'recovery');value=copy.deepcopy(d.pending);self.assertEqual(len(value['mnemonic'].split()),24);d.save();self.assertFalse(vault.path().exists());self.confirm(d)
  with patch.object(QFileDialog,'getSaveFileName',return_value=('','')) as choose:d.save();choose.assert_called_once()
  self.assertTrue(vault.path().exists());self.assertEqual(d.stage,'backup');self.assertIn('未保存',d.backup_note.text());self.assertIsNone(self.w.findChild(QPushButton,'polygon-wallet-open'))
  with patch.object(QFileDialog,'getSaveFileName',return_value=(str(model.BASE/'polygon-backup'),'')):d.backup()
  self.assertEqual(d.stage,'done');self.assertEqual(vault.read_backup(model.BASE/'polygon-backup.polwallet','secret-password'),value);self.assertEqual(d.password.text(),'');self.assertIsNone(d.pending);text=(model.BASE/'settings.json').read_text(encoding='utf-8');self.assertNotIn(value['private'],text);self.assertNotIn(value['mnemonic'],text)
 def test_seed_and_portable_restore_with_new_password(self):
  source=model.BASE/'old.polwallet';value=vault.from_seed(PHRASE);source.write_bytes(vault.BACKUP+vault.seal(value,'old-password'));d=self.dialog();d.start('seed');d.password.setText('new-password');d.confirm.setText('new-password');d.password_next();d.input.setPlainText('\n'.join(f'{i+1:02d}. {w}' for i,w in enumerate(PHRASE.split())));d.import_input();self.assertEqual(d.pending,value);d.close()
  d=self.dialog();d.start('backup');d.password.setText('new-password');d.confirm.setText('new-password');d.password_next();d.old_password.setText('old-password')
  with patch.object(QFileDialog,'getOpenFileName',return_value=(str(source),'')):d.restore_backup()
  self.assertEqual(d.pending,value);self.confirm(d)
  with patch.object(QFileDialog,'getSaveFileName',return_value=(str(model.BASE/'new.polwallet'),'')):d.save()
  self.assertEqual(vault.unlock('new-password'),value);self.assertEqual(polygon_metadata(model.load_settings()['external']['polygon']),ADDRESSES)
  with self.assertRaises(CoreError):vault.unlock('old-password')
 def test_reader_job_online_zero_and_offline_retained_value(self):
  c=self.w.controller;self.assertEqual(self.w.findChild(Amount,'polygon-quantity').raw,'鍵未設定');self.setup_pol();self.assertEqual(self.w.findChild(Amount,'polygon-quantity').raw,'残高確認中')
  with patch('nee_client.controller.Reader',side_effect=lambda chain,profile:Reader(chain,profile,httpx.MockTransport(rpc_reply))):c.request('external','polygon');self.wait(lambda:not c.busy())
  self.app.processEvents();page=self.w.scrollers['polygon'].widget();self.assertEqual(page.findChild(Amount,'polygon-quantity').raw,'0');self.assertEqual(page.findChild(Amount,'polygon-native').raw,'0');self.assertIn('ONLINE',page.findChild(QLabel,'polygon-connection').text());address=page.findChild(QLineEdit,'polygon-address');self.assertIsNotNone(address);self.assertTrue(page.findChild(ExternalCard,'polygon-token-card').isAncestorOf(address))
  c.job_event('error',{'operation':'external','environment':'polygon','code':'EXTERNAL_RPC_FAILED','retryable':False});self.assertEqual(page.findChild(Amount,'polygon-quantity').raw,'OFFLINE');self.assertIn('前回取得値: 0',page.findChild(QLabel,'polygon-previous').text());self.assertIs(self.w.scrollers['polygon'].widget(),page)
 def test_account_switch_qr_and_stale_results(self):
  self.setup_pol();c=self.w.controller;now=int(time.time());c.external_cache['polygon']={'address':ADDRESSES[0],'quantity':'17','native':'2','at':now,'height':1};c.connections['polygon']={'state':'online'};c.publish()
  with patch.object(c,'request') as request:c.select_external_account('polygon',1);request.assert_called_once_with('external','polygon')
  self.assertEqual(c.settings['external']['polygon']['address'],ADDRESSES[1]);self.assertNotIn('polygon',c.external_cache);stale={'operation':'external','environment':'polygon','context':{'_external_address':ADDRESSES[0],'_external_rpc':c.settings['external']['polygon']['rpc']},'value':{'address':ADDRESSES[0],'quantity':'99','native':'0','at':now,'height':2}};c.job_event('result',stale);self.assertNotIn('polygon',c.external_cache);c.job_event('error',{**stale,'code':'NETWORK_ERROR','retryable':False});self.assertNotIn('polygon',c.connections)
  fresh=copy.deepcopy(stale);fresh['context']['_external_address']=ADDRESSES[1];fresh['value'].update(address=ADDRESSES[1],quantity='0');c.job_event('result',fresh);self.app.processEvents();self.assertTrue(self.w.findChild(QPushButton,'polygon-account-2').isChecked());self.w.receive_dialog('polygon');self.assertEqual(self.w.sheet.findChild(QLineEdit,'receive-address').text(),ADDRESSES[1]);self.w.close_sheet();self.assertEqual(model.load_settings()['external']['polygon']['selected_account'],1)
 def test_private_import_ownership_and_timeout(self):
  d=self.dialog();d.start('private');d.password.setText('secret-password');d.confirm.setText('secret-password');d.password_next();self.assertIn('64桁',d.input_note.text());d.input.setPlainText('0x'+'0'*63+'1');d.import_input();d.checked.setChecked(True)
  with patch.object(QFileDialog,'getSaveFileName',return_value=('','')):d.save()
  self.app.processEvents();c=self.w.controller;self.assertTrue(c.key_status()['polygon']);self.assertIsNotNone(self.w.findChild(QPushButton,'polygon-account-1'));self.assertIsNone(self.w.findChild(QPushButton,'polygon-account-2'));owned=copy.deepcopy(c.settings['external']['polygon']);c.settings['external']['polygon']['address']=ADDRESSES[0];c.publish();self.assertFalse(c.key_status()['polygon']);self.assertEqual(self.w.findChild(Amount,'polygon-quantity').raw,'鍵未設定');c.settings['external']['polygon']=owned;c.publish();d.timeout_lock();self.assertIsNone(d.pending);self.assertEqual(d.password.text(),'');self.assertEqual(d.input.toPlainText(),'');self.assertEqual(d.stage,'manage')
