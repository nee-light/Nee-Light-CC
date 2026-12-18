import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication,QPushButton,QLineEdit,QCheckBox,QLabel,QPlainTextEdit
from PySide6.QtCore import QEvent
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from nee_core.protocol import CoreError
from nee_client import model,VERSION_LABEL
from nee_client.controller import Controller
from nee_client.gui import Window,Explorer
from nee_client.widgets import DrawerCard,Amount
from nee_client.external import Reader,NEET,valid_address
import httpx

class BackupTests(unittest.TestCase):
    def test_portable_backup_checks_password_network_and_public_identity(self):
        w=model.Wallet('test',os.urandom(32),True)
        encoded=model.backup_encrypt(w,'test-passphrase');raw=json.dumps(encoded).encode()
        self.assertNotIn(w.seed().encode(),raw)
        self.assertEqual(model.backup_decrypt(raw,'test-passphrase','test').account,w.account)
        for password,env in (('incorrect-password','test'),('test-passphrase','production')):
            with self.assertRaises(CoreError):model.backup_decrypt(raw,password,env)
        encoded['account_id']='nee_wrong'
        with self.assertRaises(CoreError):model.backup_decrypt(json.dumps(encoded).encode(),'test-passphrase','test')
    def test_formatting_does_not_use_float_or_drop_precision(self):
        self.assertEqual(model.format_amount('830012345678901234',18),'0.830012345678901234')
        self.assertEqual(model.format_amount('102',0,2),'102.00')
        with self.assertRaises(CoreError):model.format_amount(1.2,0)

class RPCTests(unittest.TestCase):
    def test_polygon_balances_share_block_and_validate_chain_id(self):
        seen=[]
        def reply(request):
            q=json.loads(request.content);seen.append(q)
            result={'eth_chainId':'0x89','eth_blockNumber':'0x10','eth_getBalance':hex(830012345678901234)}.get(q['method'])
            if q['method']=='eth_call':result=hex(18) if q['params'][0]['data']=='0x313ce567' else hex(150000123456789012345678)
            return httpx.Response(200,json={'id':1,'result':result})
        r=Reader('polygon',{'address':'0x'+'1'*40,'rpc':'https://rpc.example'},httpx.MockTransport(reply))
        try:value=r.refresh()
        finally:r.close()
        self.assertEqual(value['quantity'],'150000.123456789012345678')
        self.assertEqual(value['native'],'0.830012345678901234')
        self.assertTrue(all(x['params'][-1]=='0x10' for x in seen if x['method'] in ('eth_getBalance','eth_call')))
    def test_solana_sums_mint_accounts_and_uses_finalized(self):
        address='11111111111111111111111111111111'
        def reply(request):
            q=json.loads(request.content)
            if q['method']=='getBalance':result={'context':{'slot':10},'value':25123456}
            elif q['method']=='getAccountInfo':result={'value':{'data':{'parsed':{'info':{'decimals':6}}}}}
            else:result={'context':{'slot':11},'value':[{'account':{'data':{'parsed':{'info':{'mint':NEET,'owner':address,'tokenAmount':{'amount':n,'decimals':6}}}}}} for n in ('1000000','2000000')]}
            self.assertEqual(q['params'][-1]['commitment'],'finalized')
            return httpx.Response(200,json={'id':1,'result':result})
        r=Reader('solana',{'address':address,'rpc':'https://rpc.example'},httpx.MockTransport(reply))
        try:value=r.refresh()
        finally:r.close()
        self.assertEqual(value['quantity'],'3.000000');self.assertEqual(value['native'],'0.025123456')
    def test_address_validation_and_wrong_polygon_rpc(self):
        self.assertFalse(valid_address('polygon','0x123'));self.assertFalse(valid_address('solana','not a public key'))
        r=Reader('polygon',{'address':'0x'+'1'*40,'rpc':'https://rpc.example'},httpx.MockTransport(lambda _:httpx.Response(200,json={'id':1,'result':'0x1'})))
        try:
            with self.assertRaises(CoreError):r.refresh()
        finally:r.close()

class NativeTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);cls.app.setQuitOnLastWindowClosed(False)
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.patchers=[patch.object(Controller,'poll_maintenance'),patch('nee_client.history_store.ROOT',Path(self.temp.name)/'dat'),patch.object(model,'BASE',Path(self.temp.name)),patch.object(Controller,'after_settings'),patch.object(Controller,'request_history'),patch.object(model.windows_crypto,'protect',side_effect=lambda b:b'test:'+b),patch.object(model.windows_crypto,'unprotect',side_effect=lambda b:b[5:])]
  for p in self.patchers:p.start()
  self.w=Window(ROOT);self.w.show();self.wait(lambda:self.w.initialized)
 def tearDown(self):
  from shiboken6 import isValid
  if isValid(self.w):
   self.w.close();self.app.processEvents();self.app.sendPostedEvents(None,QEvent.DeferredDelete)
  if isValid(self.w):
   # A stopped foreground job does not imply that the independent maintenance
   # reader has stopped. Never destroy a QObject that still owns a QThread.
   self.wait(lambda:not isValid(self.w) or (not self.w.controller.busy() and not self.w.controller.history_jobs and self.w.controller.maintenance_job is None))
   if isValid(self.w):
    self.w.close();self.app.processEvents();self.app.sendPostedEvents(None,QEvent.DeferredDelete)
    if isValid(self.w):self.w.deleteLater();self.app.sendPostedEvents(None,QEvent.DeferredDelete)
  import gc
  gc.collect();self.app.sendPostedEvents(None,QEvent.DeferredDelete)
  for p in reversed(self.patchers):p.stop()
  self.temp.cleanup()
 def wait(self,condition,timeout=10):
  deadline=time.monotonic()+timeout
  while time.monotonic()<deadline:
   self.app.processEvents()
   if condition():return
   time.sleep(.005)
  self.fail('Native UI state did not reach expected condition')
 def test_network_chip_opens_settings_on_each_network(self):
  for env in ('production','test'):
   self.invoke('settings',environment=env)
   self.w.findChild(QPushButton,'nee-network-settings').click()
   self.assertTrue(self.w.sheet.isVisible())
   self.assertEqual(self.w.network_choice.currentData(),env)
   self.assertEqual(self.w.controller.environment,env)
   self.w.close_sheet()
 def invoke(self,action,**data):self.w.call(action,**data);self.app.processEvents();self.app.sendPostedEvents(None,QEvent.DeferredDelete)
 def find(self,kind,name,parent=None):
  w=(parent or self.w).findChild(kind,name);self.assertIsNotNone(w,name);return w
 def click(self,name,parent=None):
  widget=(parent or self.w).findChild(QPushButton,name) or (parent or self.w).findChild(Amount,name);self.assertIsNotNone(widget,name);widget.click();self.app.processEvents();self.app.sendPostedEvents(None,QEvent.DeferredDelete)
 def configure_wallet(self):
  self.invoke('settings',environment='test');wallet=model.Wallet.create('test');wallet.backed_up=True;wallet.save();self.w.controller.load_wallet();self.w.controller.settings['networks']['test']['name']='試験ドロワー';self.w.controller.publish();self.app.processEvents();return wallet
 def cache(self):
  self.w.controller.cache['test']={'at':int(time.time()),'pending':False,'account':{'balance':'102','decimals':0},'status':{'code':'RUNNING','height':5},'history':{'items':[],'next_before':0}};self.w.controller.publish();self.app.processEvents();self.app.sendPostedEvents(None,QEvent.DeferredDelete)
 def test_game_catalogue_sync_notice_follows_registry_response(self):
  self.configure_wallet()
  c=self.w.controller
  def page():return self.w.scrollers['nee'].widget()
  def notice():return page().findChild(QLabel,'game-catalogue-status')
  self.assertIn('ブロックチェーン同期中',notice().text())
  self.assertEqual(len(page().findChildren(QPushButton,'game-details')),6)
  self.assertEqual(notice().font().pixelSize(),39)
  self.assertEqual(notice().palette().color(notice().foregroundRole()).name(),'#b00020')
  self.assertTrue(notice().wordWrap())
  c.cache['test']={'info':{'chain_id':'test-chain'},'pending':True}
  c.publish()
  self.assertFalse(notice().isHidden())
  c.connections['test']={'state':'offline'}
  c.publish()
  self.assertIn('取得できません',notice().text())
  self.assertEqual(notice().font().pixelSize(),13)
  c.retry={'environment':'test','operation':'refresh','at':time.monotonic()+5,'attempt':1}
  c.publish()
  self.assertIn('再接続',notice().text())
  c.retry=None
  chain=c.settings['networks']['test'].get('chain_id') or 'test-chain'
  games=[{'app_id':aid,'game_id':aid,'name':'G0'+aid,'required_features':[feature]}
         for aid,feature in [('7','norkanoid-main-v1'),('8','neco-neko-dance-main-v1')]]
  c.cache['test']={'info':{'chain_id':chain},'games':{'games':[]},'status':{'code':'NODE_WAITING'}}
  c.connections['test']={'state':'online'}
  c.publish()
  self.assertIn('ブロックチェーン同期中',notice().text())
  c.cache['test']['status']['code']='RUNNING'
  c.publish()
  self.assertTrue(notice().isHidden())
  c.job_event('value',{'environment':'test','operation':'refresh',
                       'value':{'info':{'chain_id':chain},'games':{'games':games},'pending':False}})
  self.assertTrue(notice().isHidden())
  self.assertEqual(len(page().findChildren(QPushButton,'game-details')),8)

 def test_native_three_tabs_menus_and_no_webengine(self):
  self.assertEqual(self.w.tabs.count(),3);self.assertEqual([self.w.tabs.tabText(i) for i in range(3)],['Polygon','Solana','Nee Light Chain'])
  self.assertFalse(any(name.startswith(('PySide6.QtWebEngine','PySide6.QtWebChannel')) for name in sys.modules))
  self.assertIn(VERSION_LABEL,self.w.windowTitle());self.assertFalse(self.w.windowIcon().isNull())
 def test_native_settings_help_about_and_external_layout(self):
  self.click('nee-settings');self.assertEqual(self.w.sheet.windowTitle(),'ドロワーの基本設定');self.assertIsNone(self.w.sheet.findChild(QLineEdit,'url-test'))
  self.w.close_sheet();self.w.help_dialog();self.assertTrue(any(x.text()=='はじめに（コンセプト）' for x in self.w.sheet.findChildren(QLabel)))
  self.w.about_dialog();self.assertTrue(any(VERSION_LABEL in x.text() for x in self.w.sheet.findChildren(QLabel)))
  self.w.close_sheet();self.w.tabs.setCurrentIndex(0);self.assertEqual(self.w.pages.currentIndex(),0);self.assertTrue(any(x.text()=='ネットワーク手数料用' for x in self.w.scrollers['polygon'].findChildren(QLabel)))
 def test_new_key_requires_paper_confirmation_and_cancel_discards_pending(self):
  self.invoke('settings',environment='test');self.click('nee-create');self.click('create-begin');pending=self.w.controller.pending;self.assertIsNotNone(pending);self.assertFalse(model.wallet_path('test').exists())
  self.assertFalse(self.find(QPushButton,'seed-save').isEnabled());self.w.sheet.close();self.app.processEvents();self.assertIsNone(self.w.controller.pending)
  self.w.start_drawer('new');self.click('create-begin');pending=self.w.controller.pending;groups=pending['wallet'].seed().split()
  for n,i in enumerate(pending['indices']):self.find(QLineEdit,'seed-answer-'+str(n)).setText(groups[i])
  self.find(QCheckBox,'seed-confirm').setChecked(True);account=pending['wallet'].account;self.click('seed-save');self.assertEqual(model.Wallet.load('test').account,account);self.assertIsNone(self.w.sheet)
 def test_real_quantity_tone_stale_value_and_game_route_are_retained(self):
  self.configure_wallet();self.cache();self.assertEqual(self.find(DrawerCard,'drawer-card').property('tier'),'green');self.assertEqual(self.find(Amount,'nee-quantity').raw,'102.00');a=self.find(Amount,'nee-quantity');self.assertGreaterEqual(a.height(),a.whole.sizeHint().height());self.assertGreater(a.whole.width(),20)
  self.w.controller.error('NETWORK_ERROR',environment='test');self.app.processEvents();self.assertIn('NETWORK_ERROR',self.w.footer.text());self.assertEqual(self.find(Amount,'nee-quantity').raw,'102.00')
  route={'environment':'test','chain_id':'game-test','url':'http://127.0.0.1:8180','game_id':'slot','name':'Slots','prices':{'play':'1'}};self.w.controller.routes['test:slot']=route
  self.invoke('settings',environment='production');self.assertEqual(self.w.controller.routes['test:slot'],route);self.assertIsNone(self.w.controller.wallet)
 def test_backup_guard_then_reset_and_file_restore_keep_account(self):
  wallet=self.configure_wallet();self.w.start_drawer('reset');self.assertFalse(self.find(QPushButton,'backup-next').isEnabled())
  self.find(QLineEdit,'backup-password').setText('native-backup-password');self.find(QLineEdit,'backup-password-confirm').setText('native-backup-password');destination=Path(self.temp.name)/'backup.nlck'
  with patch('nee_client.controller.QFileDialog.getSaveFileName',return_value=(str(destination),'')):self.click('backup-save')
  self.assertNotIn(wallet.seed().encode(),destination.read_bytes());self.find(QCheckBox,'backup-confirm').setChecked(True);self.click('backup-next')
  check=self.w.sheet.findChild(QCheckBox);check.setChecked(True);self.click('reset-confirm');self.assertFalse(model.wallet_path('test').exists())
  self.click('nee-import')
  with patch('nee_client.controller.QFileDialog.getOpenFileName',return_value=(str(destination),'')):self.click('backup-select')
  self.find(QLineEdit,'restore-password').setText('native-backup-password');self.click('restore-file');self.find(QCheckBox,'restore-confirm').setChecked(True);self.click('restore-save');self.assertEqual(model.Wallet.load('test').account,wallet.account)
 def test_failed_settings_save_preserves_old_key(self):
  wallet=self.configure_wallet();self.w.controller.backup_proof=['test',wallet.public_key];replacement=model.Wallet('test',os.urandom(32),True)
  with patch.object(model,'save_settings',side_effect=OSError('blocked')):
   with self.assertRaises(OSError):self.w.controller.commit_wallet(replacement,'replacement')
  self.assertEqual(model.Wallet.load('test').account,wallet.account)
 def test_receive_full_quantity_and_copy_are_native_widgets(self):
  wallet=self.configure_wallet();self.cache();self.click('nee-quantity');self.assertEqual(self.find(QLineEdit,'full-quantity').text(),'102.00');self.w.receive_dialog('nee');self.assertEqual(self.find(QLineEdit,'receive-address').text(),wallet.account)
  self.w.close_sheet();self.click('nee-copy');self.assertEqual(self.app.clipboard().text(),wallet.account)

if __name__=='__main__':unittest.main()
