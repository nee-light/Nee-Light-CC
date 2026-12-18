import copy,json,tempfile,time,unittest,threading
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
import httpx
from PySide6.QtWidgets import QPushButton,QLabel,QFileDialog
from nee_core.protocol import CoreError
from nee_client import model,solana_wallet,polygon_wallet
from nee_client.controller import Controller
from nee_client.external import NTT,NEET
from nee_client.external_history import HistoryReader,parse_solana,movement,trim,load_cache,SYSTEM
from nee_client.external_ui import ExternalHistory,SepiaArt
from nee_client.solana_ui import SolanaWalletDialog
from nee_client.polygon_ui import PolygonWalletDialog
import test_v063 as previous
import test_v060 as sol_previous
REQUEST_HISTORY=Controller.request_history
SOL,OTHER,OTHER_ATA,ATA=sol_previous.ADDRESSES[:4];POL,POTHER=previous.ADDRESSES[:2]
SIG=solana_wallet.b58encode(bytes([3])*64);HASH='0x'+'a'*64;NOW=int(time.time())
TOKEN_2022='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'
def transaction(native=False):
 token={'programId':TOKEN_2022,'parsed':{'type':'transferChecked','info':{'mint':NEET,'source':OTHER_ATA,'destination':ATA,'tokenAmount':{'amount':'100000','decimals':6,'uiAmount':.1}}}}
 instructions=[{'programId':SYSTEM,'parsed':{'type':'transfer','info':{'source':OTHER,'destination':SOL,'lamports':1234567891}}}] if native else []
 balances=[{'accountIndex':i,'owner':a,'mint':NEET,'uiTokenAmount':{'amount':'0','decimals':6}} for i,a in [(2,SOL),(3,OTHER)]]
 return {'blockTime':NOW,'slot':17,'transaction':{'signatures':[SIG],'message':{'accountKeys':[{'pubkey':a} for a in [SOL,OTHER,ATA,OTHER_ATA]],'instructions':instructions}},'meta':{'err':None,'fee':5000,'preBalances':[10000,10000,1,1],'postBalances':[5000,10000,1,1],'preTokenBalances':balances,'postTokenBalances':balances,'innerInstructions':[{'index':0,'instructions':[token]}]}}
def native_row():return {'timeStamp':str(NOW),'from':POTHER,'to':POL,'value':'1000000000000000001','hash':HASH,'blockNumber':'100','isError':'0','txreceipt_status':'1','confirmations':'10'}
def token_row():return {'timeStamp':str(NOW),'from':POL,'to':POTHER,'contractAddress':NTT,'tokenDecimal':'18','value':'9007199254740993','hash':HASH,'logIndex':'1','statusRep':'1'}
class History064Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=patch.object(model,'BASE',Path(self.tmp.name));self.p.start();self.crypto=[patch('nee_client.history_store.ROOT',Path(self.tmp.name)/'dat'),patch.object(model.windows_crypto,'protect',side_effect=lambda b:b'fixture:'+b),patch.object(model.windows_crypto,'unprotect',side_effect=lambda b:b[8:])]
  for p in self.crypto:p.start()
 def tearDown(self):
  for p in reversed(self.crypto):p.stop()
  self.p.stop();self.tmp.cleanup()
 def test_solana_token_inner_receive_and_exact_native_amount(self):
  rows=parse_solana(SOL,SIG,transaction(True));self.assertEqual({r['asset'] for r in rows},{'SOL','NEET'});token=next(r for r in rows if r['asset']=='NEET');self.assertEqual((token['amount'],token['direction'],token['from'],token['to']),('0.100000','in',OTHER,SOL));self.assertEqual(next(r for r in rows if r['asset']=='SOL')['amount'],'1.234567891')
 def test_failed_wrong_mint_fee_only_and_float_are_not_false_transfers(self):
  tx=transaction();tx['meta']['err']={'InstructionError':[0,'failed']};self.assertEqual(parse_solana(SOL,SIG,tx),[])
  tx=transaction();tx['meta']['innerInstructions'][0]['instructions'][0]['parsed']['info']['mint']=SYSTEM;self.assertEqual(parse_solana(SOL,SIG,tx),[])
  tx=transaction();tx['meta']['innerInstructions']=[];self.assertEqual(parse_solana(SOL,SIG,tx),[])
  tx=transaction();tx['meta']['innerInstructions'][0]['instructions'][0]['parsed']['info']['tokenAmount']['amount']=.1
  with self.assertRaises(CoreError):parse_solana(SOL,SIG,tx)
 def test_token_account_signatures_detect_receipt_absent_from_owner_and_cache_details(self):
  calls=[]
  def reply(req):
   q=json.loads(req.content);m=q['method'];calls.append((m,q['params']))
   if m=='getSlot':result=17
   elif m=='getFirstAvailableBlock':result=1
   elif m=='getBlockTime':result=NOW if q['params'][0]==17 else NOW-8*86400
   elif m=='getTokenAccountsByOwner':result={'value':[{'pubkey':ATA,'account':{'data':{'parsed':{'info':{'mint':NEET,'owner':SOL,'tokenAmount':{'decimals':6}}}}}}]}
   elif m=='getSignaturesForAddress':result=[] if q['params'][0]==SOL else [{'signature':SIG,'slot':17,'blockTime':NOW,'err':None}]
   else:result=transaction()
   return httpx.Response(200,json={'id':1,'result':result})
  profile={'address':SOL,'rpc':'https://rpc.example'}
  for _ in range(2):
   reader=HistoryReader('solana',profile,rpc_transport=httpx.MockTransport(reply))
   try:value=reader.refresh()
   finally:reader.close()
   self.assertEqual(value['items'][0]['amount'],'0.100000');self.assertIn(value['status'],('ok','partial'))
  self.assertEqual(sum(m=='getTransaction' for m,p in calls),1);self.assertTrue(any(m=='getSignaturesForAddress' and p[0]==ATA for m,p in calls));self.assertEqual(load_cache('solana',profile)['items'],value['items']);self.assertFalse(load_cache('solana',{'address':OTHER,'rpc':'https://rpc.example'}))
 def test_latest_ten_no_calendar_cutoff_dedup_and_self_transfer(self):
  rows=[movement('polygon',POL,'POL',n+1,0,POTHER,POL,NOW-n,HASH,n) for n in range(15)];old={**rows[0],'id':'old','time':NOW-3*366*86400};self.assertEqual(len(trim(rows+rows+[old],NOW)),10);self.assertEqual(trim([old],NOW),[old]);self.assertEqual(trim(rows,NOW)[0]['amount'],'1');self.assertEqual(movement('polygon',POL,'POL',1,0,POL,POL,NOW,HASH,1)['direction'],'self')
class Gui064Tests(unittest.TestCase):
 setUpClass=classmethod(previous.PolygonGuiTests.setUpClass.__func__);setUp=previous.PolygonGuiTests.setUp;tearDown=previous.PolygonGuiTests.tearDown;wait=previous.PolygonGuiTests.wait;invoke=previous.PolygonGuiTests.invoke;setup_pol=previous.PolygonGuiTests.setup_pol;dialog=previous.PolygonGuiTests.dialog
 def test_direct_seed_password_and_backup_dialog_for_both_chains(self):
  self.setup_pol();v=solana_wallet.from_seed(previous.PHRASE);solana_wallet.save(v,'secret-password')
  for chain,klass,vault in [('polygon',PolygonWalletDialog,polygon_wallet),('solana',SolanaWalletDialog,solana_wallet)]:
   self.w.external_settings(chain);sheet=self.w.sheet;self.assertIsNotNone(sheet.findChild(QPushButton,chain+'-seed-open'));self.assertIsNotNone(sheet.findChild(QPushButton,chain+'-backup-open'));self.assertEqual(sheet.findChild(QPushButton,chain+'-wallet-manage').text(),'鍵の管理');self.w.close_sheet()
   d=klass(self.w,action='seed');self.dialogs.append(d);d.unlock_password.setText('wrong-password');d.show_seed();self.assertFalse(d.manage_output.toPlainText());d.unlock_password.setText('secret-password');d.show_seed();self.assertIn('01. abandon',d.manage_output.toPlainText());d.timeout_lock();self.assertFalse(d.manage_output.toPlainText());d.close()
   d=klass(self.w,action='backup');self.dialogs.append(d);d.unlock_password.setText('secret-password');target=model.BASE/('copy.'+('polwallet' if chain=='polygon' else 'solwallet'))
   with patch.object(QFileDialog,'getSaveFileName',return_value=(str(target),'')) as choose:d.backup();choose.assert_called_once()
   self.assertEqual(vault.read_backup(target,'secret-password')['chain'],chain);d.close()
 def test_history_omits_fractional_padding_only_and_preserves_cached_amounts(self):
  for chain,owner,other,tx,cases in (
   ('polygon',POL,POTHER,HASH,[('NTT','20.000000000000000000','20'),('NTT','100.000000000000000000','100'),
                              ('POL','1.000000000000000000','1'),('POL','0.000000000000000001','0.000000000000000001'),
                              ('NTT','1000','1000'),('NTT','9007199254740993.010200000000000000','9007199254740993.0102')]),
   ('solana',SOL,OTHER,SIG,[('SOL','0.010000000','0.01'),('NEET','5.000000','5'),
                           ('NEET','0.100000','0.1'),('SOL','0.000000001','0.000000001')])):
   history=self.w.findChild(ExternalHistory,chain+'-history')
   items=[dict(asset=asset,amount=raw,time=NOW,txid=tx,direction=('out','in','self')[i%3],**{'from':owner,'to':other})
          for i,(asset,raw,shown) in enumerate(cases)]
   original=copy.deepcopy(items)
   for status in ('error','ok'):
    history.present({'status':status,'items':items})
    labels=history.findChildren(QLabel,'history-amount')
    self.assertEqual(len(labels),len(cases))
    for row,(asset,raw,shown) in zip(labels,cases):
     self.assertTrue(row.text().endswith('   '+shown+' '+asset),row.text())
     if raw!=shown:self.assertEqual(row.toolTip(),raw+' '+asset)
    self.assertEqual(items,original)
 def test_90_seconds_currency_icon_direction_and_original_sepia(self):
  self.setup_pol();c=self.w.controller;self.assertEqual(c.external_timer.interval(),90000)
  with patch.object(c,'request') as request:c.external_timer.timeout.emit();self.assertEqual(request.call_args.args[:2],('external','polygon'))
  row=movement('polygon',POL,'POL',1,0,POTHER,POL,NOW,HASH,0);c.external_history['polygon']={'address':POL,'rpc':c.settings['external']['polygon']['rpc'],'status':'ok','at':NOW,'items':[row]};c.publish();self.app.processEvents();history=self.w.findChild(ExternalHistory,'polygon-history');icon=history.findChild(QLabel,'history-icon-pol');self.assertIsNotNone(icon);history.present(c.external_history['polygon'],True);self.assertIs(history.findChild(QLabel,'history-icon-pol'),icon);self.assertTrue(any('相手 ⇒ 自分' in w.text() for w in history.findChildren(QLabel)));sepia=self.w.findChild(SepiaArt,'sepia-art');self.assertFalse(sepia.pixmap.isNull());self.assertAlmostEqual(sepia.pixmap.width()/sepia.pixmap.height(),1506/919,places=2)
 def test_late_history_dropped_and_failure_preserves_online_balance(self):
  self.setup_pol();c=self.w.controller;p=c.settings['external']['polygon'];c.connections['polygon']={'state':'online'};c.external_cache['polygon']={'address':POL,'quantity':'9','native':'1','height':1,'at':NOW};c.history_event('result',{'environment':'polygon','context':{'_external_address':POTHER,'_external_rpc':p['rpc']},'value':{'items':[{}]}});self.assertNotEqual(c.external_history.get('polygon',{}).get('items'),[{}]);c.history_event('error',{'environment':'polygon','context':{'_external_address':POL,'_external_rpc':p['rpc']},'code':'EXTERNAL_HISTORY_UNAVAILABLE'});self.assertEqual(c.connections['polygon']['state'],'online');self.assertEqual(c.external_cache['polygon']['quantity'],'9');self.assertEqual(c.external_history['polygon']['status'],'error')
 def test_history_job_runs_during_core_retry_and_shutdown_waits_for_it(self):
  self.setup_pol();c=self.w.controller;profile=dict(c.settings['external']['polygon']);c.retry={'at':time.monotonic()+100,'environment':c.environment,'attempt':1};release=threading.Event()
  class Fake:
   def __init__(self,*a,**k):self.cancel=k['cancel']
   def refresh(self):release.wait(2);return {'address':profile['address'],'rpc':profile['rpc'],'items':[],'status':'ok','at':NOW}
   def close(self):pass
  with patch('nee_client.controller.HistoryReader',Fake):
   REQUEST_HISTORY(c,'polygon',True);self.assertIn('polygon',c.history_jobs);self.assertFalse(c.shutdown());release.set();self.wait(lambda:not c.history_jobs)
