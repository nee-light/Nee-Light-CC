import copy,json,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QLabel,QPushButton,QLineEdit,QFileDialog
from nee_core.protocol import CoreError
from nee_client import model,solana_wallet as vault,CORE_RELEASE,CLIENT_API_VERSION
from nee_client.solana_ui import SolanaWalletDialog
from nee_client.account_state import solana_metadata,view
from nee_client.widgets import Amount,ExternalCard
import test_native_client as native

PHRASE='abandon '*11+'about'
ADDRESSES=['HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk','Hh8QwFUA6MtVu1qAoq12ucvFHNwCcVTV7hpWjeY1Hztb','7WktogJEd2wQ9eH2oWusmcoFTgeYi6rS632UviTBJ2jm','3YqEpfo3c818GhvbQ1UmVY1nJxw16vtu4JB9peJXT94k','6nod592sTfEWD3VSVPdQndLMVBCNmMc6ngt7MyGBK21j']

class SeedAndAccountsTests(unittest.TestCase):
 def test_numbered_display_plain_whitespace_and_fullwidth_restore_same_key(self):
  value=vault.from_seed(PHRASE)
  for n in (12,24):
   phrase=PHRASE if n==12 else 'abandon '*23+'art';words=phrase.split();expected=vault.from_seed(phrase)
   for text in ('\n'.join(f'{i+1:02d}. {w}' for i,w in enumerate(words)),'   '.join(f'{i+1:02d}.{w}' for i,w in enumerate(words)),phrase.upper().replace(' ','\t\n'),''.join(chr(ord(c)+0xfee0) if '!'<=c<='~' else '\u3000' for c in phrase)):
    self.assertEqual(vault.from_seed(text),expected)
  for text in ('02. '+PHRASE,'\n'.join(f'{1 if i==2 else i+1:02d}. {w}' for i,w in enumerate(PHRASE.split())),PHRASE.replace(' ',' , ')):
   with self.assertRaises(CoreError):vault.from_seed(text)
 def test_five_known_accounts_and_legacy_first_address_are_stable(self):
  value=vault.from_seed(PHRASE);self.assertEqual(value['address'],ADDRESSES[0]);self.assertEqual(vault.public_accounts(value),ADDRESSES);vault.validate(value)
  pair=bytes.fromhex(value['private'])+vault.public(bytes.fromhex(value['private']));single=vault.from_private(vault.b58encode(pair));self.assertEqual(vault.public_accounts(single),[ADDRESSES[0]])
 def test_client_only_wire_version_is_unchanged(self):self.assertEqual((CORE_RELEASE,CLIENT_API_VERSION),('0.8.0','0.4.2'))

class Gui060Tests(unittest.TestCase):
 setUpClass=classmethod(native.NativeTests.setUpClass.__func__);wait=native.NativeTests.wait;invoke=native.NativeTests.invoke
 def setUp(self):native.NativeTests.setUp(self);self.dialogs=[]
 def tearDown(self):
  from shiboken6 import isValid
  for d in self.dialogs:
   if isValid(d):d.close()
  native.NativeTests.tearDown(self)
 def wallet_dialog(self):
  d=SolanaWalletDialog(self.w);self.dialogs.append(d);return d
 def confirm_words(self,d):
  d.checked.setChecked(True)
  for field,index in zip(d.answers,d.indices):field.setText(d.pending['mnemonic'].split()[index])
 def setup_sol(self,seed=True):
  value=vault.from_seed(PHRASE)
  if not seed:value=vault.from_private(vault.b58encode(bytes.fromhex(value['private'])+vault.public(bytes.fromhex(value['private']))))
  vault.save(value,'secret-password');d=self.wallet_dialog();d.unlock_password.setText('secret-password');d.unlock();return value,d
 def test_password_precedes_generation_and_backup_save_dialog_is_automatic(self):
  d=self.wallet_dialog();d.start('new')
  with patch.object(vault,'generate',wraps=vault.generate) as generate:
   d.password.setText('short');d.confirm.setText('short');d.password_next();generate.assert_not_called();self.assertEqual(d.stage,'password')
   d.password.setText('secret-password');d.confirm.setText('secret-password');d.password_next();generate.assert_called_once()
  original=dict(d.pending);self.assertEqual(d.stage,'recovery');self.assertFalse(vault.path().exists())
  d.save();self.assertFalse(vault.path().exists());self.confirm_words(d)
  destination=model.BASE/'saved-backup'
  with patch.object(QFileDialog,'getSaveFileName',return_value=(str(destination),'')) as choose,patch('httpx.Client',side_effect=AssertionError('offline')):d.save();choose.assert_called_once()
  self.assertTrue(vault.path().exists());self.assertEqual(d.stage,'done');self.assertTrue(d.backup_saved);self.assertIn('保存済み',d.done_text.text());self.assertEqual(vault.read_backup(str(destination)+'.solwallet','secret-password'),original)
  self.assertEqual(d.password.text(),'');self.assertIsNone(d.pending);self.assertEqual(d.output.toPlainText(),'')
  settings=(model.BASE/'settings.json').read_text(encoding='utf-8');self.assertNotIn(original['private'],settings);self.assertNotIn(original['mnemonic'],settings);self.assertEqual(len(model.load_settings()['external']['solana']['accounts']),5)
 def test_cancelled_export_retains_key_and_reports_unbacked_then_can_retry(self):
  d=self.wallet_dialog();d.start('new');d.password.setText('secret-password');d.confirm.setText('secret-password');d.password_next();self.confirm_words(d)
  with patch.object(QFileDialog,'getSaveFileName',return_value=('','')):d.save()
  self.assertTrue(vault.path().exists());self.assertEqual(d.stage,'backup');self.assertIn('未保存',d.backup_note.text());self.assertFalse(d.backup_saved);again=self.wallet_dialog();self.assertIn('未保存',again.backup_status.text());again.close()
  with patch.object(QFileDialog,'getSaveFileName',return_value=(str(model.BASE/'retry.solwallet'),'')):d.backup()
  self.assertEqual(d.stage,'done');self.assertTrue(d.backup_saved)
 def test_old_vault_unlock_adds_accounts_without_replacing_key_or_first_address(self):
  value=vault.from_seed(PHRASE);vault.save(value,'secret-password');raw=vault.path().read_bytes();self.w.controller.settings['external']['solana']['address']=value['address'];d=self.wallet_dialog();self.assertEqual(d.stage,'manage');d.unlock_password.setText('secret-password');d.unlock()
  profile=self.w.controller.settings['external']['solana'];self.assertEqual(profile['accounts'],ADDRESSES);self.assertEqual(profile['address'],ADDRESSES[0]);self.assertEqual(raw,vault.path().read_bytes());self.assertEqual(solana_metadata(model.load_settings()['external']['solana']),ADDRESSES)
 def test_switch_changes_address_balance_and_qr_and_drops_old_job_results(self):
  _,d=self.setup_sol();c=self.w.controller;now=int(time.time());c.external_cache['solana']={'address':ADDRESSES[0],'quantity':'17','native':'2','at':now,'height':1};c.connections['solana']={'state':'online'};c.publish();self.app.processEvents()
  with patch.object(c,'request') as request:c.select_external_account('solana',1);request.assert_called_once_with('external','solana')
  self.assertEqual(c.settings['external']['solana']['address'],ADDRESSES[1]);self.assertNotIn('solana',c.external_cache)
  stale={'operation':'external','environment':'solana','context':{'_external_address':ADDRESSES[0],'_external_rpc':c.settings['external']['solana']['rpc']},'value':{'address':ADDRESSES[0],'quantity':'99','native':'0','at':now,'height':2}}
  c.job_event('result',stale);self.assertNotIn('solana',c.external_cache)
  error={**stale,'code':'NETWORK_ERROR','retryable':False};c.job_event('error',error);self.assertNotIn('solana',c.connections)
  fresh=copy.deepcopy(stale);fresh['context']['_external_address']=ADDRESSES[1];fresh['value'].update(address=ADDRESSES[1],quantity='0',height=3);c.job_event('result',fresh);self.app.processEvents()
  self.assertEqual(self.w.scrollers['solana'].findChild(Amount,'solana-quantity').raw,'0');self.assertTrue(self.w.findChild(QPushButton,'solana-account-2').isChecked());self.assertFalse(self.w.findChild(QPushButton,'solana-account-1').isChecked())
  self.w.receive_dialog('solana');self.assertEqual(self.w.sheet.findChild(QLineEdit,'receive-address').text(),ADDRESSES[1]);self.w.close_sheet()
 def test_single_private_key_and_setup_button_visibility(self):
  self.w.controller.publish();self.assertIsNotNone(self.w.findChild(QPushButton,'solana-wallet-open'));self.setup_sol(False);self.app.processEvents();self.assertIsNone(self.w.findChild(QPushButton,'solana-wallet-open'));self.assertIsNotNone(self.w.findChild(QPushButton,'solana-account-1'));self.assertIsNone(self.w.findChild(QPushButton,'solana-account-2'))
 def test_key_missing_checking_online_zero_offline_previous_value_and_no_page_rebuild(self):
  c=self.w.controller;c.publish();self.app.processEvents();self.assertEqual(self.w.findChild(Amount,'solana-quantity').raw,'鍵未設定');self.setup_sol();self.app.processEvents();page=self.w.scrollers['solana'].widget();amount=page.findChild(Amount,'solana-quantity');self.assertEqual(amount.raw,'残高確認中')
  now=int(time.time());c.job_event('result',{'operation':'external','environment':'solana','value':{'address':ADDRESSES[0],'quantity':'0','native':'0','at':now,'height':7}});self.assertEqual(amount.raw,'0');self.assertIn('ONLINE',page.findChild(QLabel,'solana-connection').text())
  c.job_event('error',{'operation':'external','environment':'solana','code':'EXTERNAL_RPC_FAILED','retryable':False});self.assertEqual(amount.raw,'OFFLINE');self.assertIn('前回取得値: 0',page.findChild(QLabel,'solana-previous').text());self.assertIs(self.w.scrollers['solana'].widget(),page)
  native.NativeTests.configure_wallet(self);native.NativeTests.cache(self);c.connections['test']={'state':'offline'};c.publish();self.assertEqual(self.w.findChild(Amount,'nee-quantity').raw,'OFFLINE');self.assertIn('前回取得値',self.w.findChild(QLabel,'nee-previous').text())
 def test_headings_and_marks_are_uniform_and_close_clears_secrets(self):
  self.assertEqual(self.w.findChild(QLabel,'nee-connection').text(),'鍵未設定');self.assertIsNotNone(self.w.findChild(ExternalCard));d=self.wallet_dialog();d.start('new');d.password.setText('secret-password');d.confirm.setText('secret-password');d.password_next();d.close();self.assertEqual(d.password.text(),'');self.assertEqual(d.output.toPlainText(),'');self.assertIsNone(d.pending)

 def test_numbered_seed_restore_uses_same_five_accounts_and_exports_backup(self):
  d=self.wallet_dialog();d.start('seed');d.password.setText('restored-password');d.confirm.setText('restored-password');d.password_next();self.assertEqual(d.stage,'input')
  d.input.setPlainText('\n'.join(f'{i+1:02d}. {w}' for i,w in enumerate(PHRASE.split())));d.import_input();self.assertEqual(d.pending['address'],ADDRESSES[0]);self.confirm_words(d)
  with patch.object(QFileDialog,'getSaveFileName',return_value=(str(model.BASE/'restored.solwallet'),'')):d.save()
  self.assertEqual(d.stage,'done');self.assertEqual(solana_metadata(self.w.controller.settings['external']['solana']),ADDRESSES)
 def test_portable_backup_restore_accepts_old_password_and_saves_new_password(self):
  value=vault.from_seed(PHRASE);source=model.BASE/'existing.solwallet';source.write_bytes(vault.BACKUP+vault.seal(value,'old-password'))
  d=self.wallet_dialog();d.start('backup');d.password.setText('new-password');d.confirm.setText('new-password');d.password_next();d.old_password.setText('old-password')
  with patch.object(QFileDialog,'getOpenFileName',return_value=(str(source),'')):d.restore_backup()
  self.assertEqual(d.pending,value);self.confirm_words(d)
  with patch.object(QFileDialog,'getSaveFileName',return_value=(str(model.BASE/'new-backup.solwallet'),'')):d.save()
  self.assertEqual(d.stage,'done');self.assertEqual(vault.unlock('new-password'),value)
  with self.assertRaises(CoreError):vault.unlock('old-password')

 def test_unowned_public_address_is_not_reported_as_key_configured(self):
  self.setup_sol();c=self.w.controller;owned=copy.deepcopy(c.settings['external']['solana']);c.settings['external']['solana']['address']='11111111111111111111111111111111';c.publish()
  self.assertFalse(c.snapshot()['key_status']['solana']);self.assertEqual(self.w.findChild(Amount,'solana-quantity').raw,'鍵未設定')
  c.settings['external']['solana']=owned;c.publish();self.assertTrue(c.snapshot()['key_status']['solana'])
