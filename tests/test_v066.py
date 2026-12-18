"""Weekly public history persistence, resumable pages and compatibility UI."""
import copy,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import test_v064 as old
import test_v065 as polygon
from nee_core.protocol import CoreError
from nee_client import history_store,model,VERSION,BUILD
from nee_client.external_history import HistoryReader,load_cache,clean_solana_state
from nee_client.external import Reader
from nee_client.external_safety import warning
from PySide6.QtWidgets import QPushButton,QLabel
from nee_client.external_ui import ExternalHistory

NOW=int(time.time())
def row(n=0,at=None):return {'id':'0x'+'a'*64+':NTT:log-'+str(n),'asset':'NTT','amount':'0.100000000000000000','direction':'in','from':old.POTHER,'to':old.POL,'time':NOW-n if at is None else at,'txid':'0x'+'a'*64}

class Store066Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.p=patch.object(history_store,'ROOT',self.root/'dat');self.p.start();self.profile={'address':old.POL,'rpc':'https://rpc.example'}
 def tearDown(self):self.p.stop();self.temp.cleanup()
 def test_executable_location_and_day_records_keep_more_than_ten_and_exact_units(self):
  s=history_store.Store('polygon',self.profile,NOW).load();rows=[row(i,at=NOW-(i%7)*86400) for i in range(35)];stats=s.save(rows,{'scope':{},'polygon_progress':{'next':17}},NOW)
  loaded=history_store.Store('polygon',self.profile,NOW).load();self.assertEqual(len(loaded.items),35);self.assertEqual(loaded.state['polygon_progress']['next'],17);self.assertEqual(loaded.items[0]['amount'],'0.100000000000000000');self.assertEqual(stats['day_files'],7);self.assertTrue(str(s.path).startswith(str(self.root/'dat/pol/hist')))
  for p in s.path.glob('????-??-??-*.json'):self.assertTrue(p.name[:10].count('-')==2)
 def test_expiry_uses_last_confirmation_not_last_transaction_and_zero_rows_persist(self):
  s=history_store.Store('polygon',self.profile,NOW);s.save([],{'scope':{'from_time':NOW-7*86400,'to_time':NOW}},NOW)
  self.assertFalse(history_store.Store('polygon',self.profile,NOW+6*86400).load().reset_reason);self.assertTrue(history_store.Store('polygon',self.profile,NOW+8*86400).load().reset_reason)
  self.assertEqual(history_store.Store('polygon',self.profile,NOW+6*86400).load().items,[])
 def test_retention_corrupt_day_reset_and_other_files_are_preserved(self):
  s=history_store.Store('polygon',self.profile,NOW);s.save([row(1,at=NOW-8*86400),row(2)],{'scope':{}},NOW);self.assertEqual(len(s.items),1)
  unrelated=s.path/'wallet.dpapi';unrelated.write_bytes(b'unrelated');f=s.path/next(iter(s.manifest['days'].values()))['file'];f.write_bytes(b'corrupt');loaded=history_store.Store('polygon',self.profile,NOW).load();self.assertEqual(loaded.reset_reason,'invalid');self.assertFalse(loaded.items);loaded.save([],{'scope':{}},NOW);self.assertEqual(unrelated.read_bytes(),b'unrelated')
 def test_address_rpc_and_chain_are_separated_and_secret_fields_are_not_saved(self):
  s=history_store.Store('polygon',self.profile,NOW);s.save([{**row(),'private_key':'not-for-history','mnemonic':'do-not-save'}],{},NOW)
  text=''.join(p.read_text(encoding='utf-8') for p in s.path.glob('*.json'));self.assertNotIn('do-not-save',text);self.assertNotIn('not-for-history',text);self.assertNotEqual(s.path,history_store.directory('polygon',{**self.profile,'address':old.POTHER}));self.assertFalse(history_store.Store('polygon',{**self.profile,'rpc':'https://other.example'},NOW).load().items)
 def test_failure_before_manifest_commit_keeps_previous_generation_readable(self):
  s=history_store.Store('polygon',self.profile,NOW);s.save([row()],{},NOW)
  with patch('nee_client.history_store.write_json',side_effect=PermissionError('read only')):
   with self.assertRaises(PermissionError):s.save([row(),row(1)],{},NOW)
  self.assertEqual(len(history_store.Store('polygon',self.profile,NOW).load().items),1)

class Polygon066Tests(unittest.TestCase):
 reader=polygon.Rpc065Tests.reader
 def setUp(self):polygon.Rpc065Tests.setUp(self);self.clock=patch('nee_client.external_history.time.time',return_value=NOW);self.clock.start()
 def tearDown(self):self.clock.stop();polygon.Rpc065Tests.tearDown(self)
 def response(self,request):
  q=json.loads(request.content)
  if q['method']=='eth_getBlockByNumber':
   n=polygon.HEIGHT if q['params'][0]=='finalized' else int(q['params'][0],16);return httpx.Response(200,json={'id':1,'result':{'number':hex(n),'hash':polygon.BLOCK,'timestamp':hex(NOW-(polygon.HEIGHT-n)*10)}})
  return polygon.Rpc065Tests.response(self,request)
 def test_week_is_scanned_even_after_receipt_and_date_is_block_boundary(self):
  self.logs=[polygon.log(block=polygon.HEIGHT-20000,amount=10**17)];first=self.reader().refresh();self.assertEqual(len(first['items']),1);self.assertGreaterEqual(first['scope']['from_time'],NOW-7*86400);self.assertLess(first['scope']['from_time'],first['items'][0]['time']);self.assertEqual(first['polygon_progress']['next'],polygon.HEIGHT-60000)
  second=self.reader().refresh();self.assertEqual(second['polygon_progress']['next'],-1);self.assertAlmostEqual(second['scope']['from_time'],NOW-7*86400,delta=3);self.assertEqual(len(second['items']),1)
  self.calls.clear();third=self.reader().refresh();self.assertFalse(any(m=='eth_getLogs' for m,p in self.calls));self.assertEqual(third['items'],second['items'])
 def test_storage_readonly_is_visible_without_losing_fetched_result(self):
  self.logs=[polygon.log()]
  with patch('nee_client.history_store.Store.save',side_effect=PermissionError):v=self.reader().refresh()
  self.assertTrue(v['storage_error']);self.assertTrue(v['items']);self.assertIn('保存できません',v['note'])
 def test_all_week_rows_are_saved_while_display_remains_ten(self):
  self.logs=[polygon.log(index=i,amount=i+1) for i in range(30)];v=self.reader().refresh();self.assertEqual(len(v['items']),10);self.assertEqual(v['storage']['records'],30);self.assertGreater(v['metrics']['rpc_calls'],0);self.assertGreater(v['metrics']['response_bytes'],0)

class Solana066Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.patch=patch.object(history_store,'ROOT',Path(self.temp.name)/'dat');self.patch.start();self.rate=patch('nee_client.external_history.REQUEST_INTERVAL',0);self.rate.start();self.calls=[];self.count=50;self.readers=[];self.fail=False
  self.signatures=[old.solana_wallet.b58encode(bytes([i+1])*64) for i in range(70)]
 def tearDown(self):
  for r in self.readers:r.close()
  self.rate.stop();self.patch.stop();self.temp.cleanup()
 def response(self,req):
  q=json.loads(req.content);m=q['method'];p=q['params'];self.calls.append((m,p))
  if m=='getSlot':v=10000
  elif m=='getBlockTime':v=NOW if p[0]==10000 else NOW-8*86400 if p[0]==1 else NOW-(10000-p[0])*30
  elif m=='getFirstAvailableBlock':v=1
  elif m=='getTokenAccountsByOwner':v={'value':[]}
  elif m=='getSignaturesForAddress':
   config=p[1];data=self.signatures[:self.count];start=data.index(config['before'])+1 if config.get('before') in data else 0;stop=data.index(config['until']) if config.get('until') in data else len(data);v=[{'signature':sig,'slot':9000-i,'blockTime':NOW-30000-i*30,'err':None} for i,sig in enumerate(data) if start<=i<stop][:config['limit']]
  elif m=='getTransaction':
   if self.fail:return httpx.Response(503)
   i=self.signatures.index(p[0]);v=old.transaction(True);v['transaction']['signatures']=[p[0]];v['slot']=9000-i;v['blockTime']=NOW-30000-i*30
  else:raise AssertionError(m)
  return httpx.Response(200,json={'id':1,'result':v})
 def run_reader(self):
  r=HistoryReader('solana',{'address':old.SOL,'rpc':'https://rpc.example'},rpc_transport=httpx.MockTransport(self.response));self.readers.append(r);return r.refresh()
 def test_page_of_fifty_resumes_pending_details_after_restart_without_loss(self):
  a=self.run_reader();self.assertEqual(a['storage']['records'],40);self.assertEqual(len(a['items']),10);self.assertEqual(a['status'],'partial')
  for _ in range(4):c=self.run_reader()
  store=history_store.Store('solana',self.readers[-1].profile).load();self.assertEqual(len(store.items),100);self.assertTrue(store.state['solana_progress']['sources'][old.SOL]['done']);self.assertEqual(sum(m=='getTransaction' for m,p in self.calls),50)
  self.calls.clear();self.run_reader();self.assertFalse(any(m=='getTransaction' for m,p in self.calls))
 def test_detail_failure_keeps_pending_page_for_retry(self):
  self.count=2;self.fail=True;a=self.run_reader();self.assertEqual(a['items'],[]);self.assertEqual(a['status'],'partial');self.fail=False;b=self.run_reader();self.assertEqual(b['storage']['records'],4)
 def test_new_head_gap_larger_than_page_is_not_lost(self):
  self.count=1;self.run_reader();self.signatures=list(reversed(self.signatures[1:61]))+[self.signatures[0]];self.count=61
  for _ in range(5):self.run_reader()
  store=history_store.Store('solana',self.readers[-1].profile).load();self.assertEqual(len(store.items),122);state=store.state['solana_progress']['sources'][old.SOL];self.assertFalse(state.get('gap_target'));self.assertEqual(state['head'],self.signatures[0])

class Gui066Tests(unittest.TestCase):
 setUpClass=classmethod(old.Gui064Tests.setUpClass.__func__);setUp=old.Gui064Tests.setUp;tearDown=old.Gui064Tests.tearDown;wait=old.Gui064Tests.wait;invoke=old.Gui064Tests.invoke;setup_pol=old.Gui064Tests.setup_pol;dialog=old.Gui064Tests.dialog
 def test_compatibility_error_disables_receive_and_success_clears_warning(self):
  self.setup_pol();c=self.w.controller;p=c.settings['external']['polygon'];c.job_event('error',{'operation':'external','environment':'polygon','code':'EXTERNAL_PROTOCOL_CHANGED','retryable':False});self.app.processEvents();page=self.w.scrollers['polygon'].widget();self.assertFalse(page.findChild(QPushButton,'polygon-receive').isEnabled());self.assertIn('Ver '+VERSION,page.findChild(QLabel,'polygon-compat-warning').text());self.assertTrue(warning(c.snapshot(),'polygon'))
  c.job_event('error',{'operation':'external','environment':'polygon','code':'EXTERNAL_RPC_FAILED','retryable':False});self.assertTrue(warning(c.snapshot(),'polygon'))
  c.job_event('result',{'operation':'external','environment':'polygon','context':{'_external_address':p['address'],'_external_rpc':p['rpc']},'value':{'address':p['address'],'quantity':'0','native':'0','at':NOW,'height':1}});self.assertFalse(warning(c.snapshot(),'polygon'));self.assertTrue(page.findChild(QPushButton,'polygon-receive').isEnabled())
 def test_timeout_and_history_error_do_not_become_protocol_upgrade_warning(self):
  self.setup_pol();c=self.w.controller;p=c.settings['external']['polygon'];c.job_event('error',{'operation':'external','environment':'polygon','code':'EXTERNAL_RPC_FAILED','retryable':False});self.assertFalse(warning(c.snapshot(),'polygon'));c.history_event('error',{'environment':'polygon','context':{'_external_address':p['address'],'_external_rpc':p['rpc']},'code':'HISTORY_VERSION_UNSUPPORTED'});self.assertFalse(warning(c.snapshot(),'polygon'))
 def test_counterparty_copy_date_label_compact_buttons_and_fee_icon(self):
  self.setup_pol();c=self.w.controller;p=c.settings['external']['polygon'];record={'address':p['address'],'rpc':p['rpc'],'items':[{**row(),'to':p['address']}],'status':'ok','scope':{'from_time':NOW-86400,'to_time':NOW,'contiguous':True},'at':NOW};c.external_history['polygon']=record;c.publish();self.app.processEvents();history=self.w.findChild(ExternalHistory,'polygon-history');copy_button=history.findChild(QPushButton,'history-copy-address');self.assertEqual(copy_button.text(),'相手のアドレスをコピー');self.assertIn(time.strftime('%Y-%m-%d %H:%M',time.localtime(NOW-86400)),history.message.text());self.assertNotIn('確認ブロック',history.message.text());self.assertLess(copy_button.width(),history.width()*.45)
  with patch.object(self.w,'call') as call:copy_button.click();self.assertEqual(call.call_args.kwargs['text'],old.POTHER)
  from nee_client.widgets import Art
  self.assertIsNotNone(self.w.findChild(QLabel,'polygon-compat-warning'));self.assertFalse(self.w.findChild(Art,'polygon-fee-icon').pixmap.isNull())

class RpcSafety066Tests(unittest.TestCase):
 def test_successful_schema_change_is_distinct_from_transport_and_method_error(self):
  profile={'address':old.SOL,'rpc':'https://rpc.example'}
  for response,expected in [(httpx.Response(429),'EXTERNAL_RPC_FAILED'),(httpx.Response(200,json={'id':1,'error':{'code':-32601}}),'EXTERNAL_RPC_UNSUPPORTED'),(httpx.Response(200,json={'id':1,'result':{'new_format':True}}),'EXTERNAL_PROTOCOL_CHANGED')]:
   r=Reader('solana',profile,httpx.MockTransport(lambda _,v=response:v))
   try:
    with self.assertRaises(CoreError) as e:r.refresh()
    self.assertEqual(e.exception.code,expected)
   finally:r.close()
