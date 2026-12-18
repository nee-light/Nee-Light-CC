"""Recent public-chain history: bounded RPC scans, exact units and no API keys."""
import copy,json,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import test_v064 as base
from nee_core.protocol import CoreError
from nee_client import model
from nee_client.external_history import HistoryReader,parse_polygon_log,NTT,POL_NATIVE,TRANSFER,POL_TRANSFER,address_topic,MAX_LOG_CALLS,cache_path,load_cache
from PySide6.QtWidgets import QPushButton,QLabel

NOW=int(time.time());HEIGHT=1000000;BLOCK='0x'+'d'*64;TX='0x'+'a'*64
def log(asset='NTT',source=base.POTHER,dest=base.POL,amount=9007199254740993,index=1,block=HEIGHT):
 topics=[TRANSFER,address_topic(source),address_topic(dest)] if asset=='NTT' else [POL_TRANSFER,address_topic(POL_NATIVE),address_topic(source),address_topic(dest)]
 return {'address':NTT if asset=='NTT' else POL_NATIVE,'topics':topics,'data':'0x'+f'{amount:064x}'+('0'*256 if asset=='POL' else ''),'removed':False,'blockNumber':hex(block),'blockHash':BLOCK,'transactionHash':TX,'logIndex':hex(index)}

class Rpc065Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.base=patch.object(model,'BASE',Path(self.temp.name));self.base.start();self.rate=patch('nee_client.external_history.REQUEST_INTERVAL',0);self.rate.start();self.storage=patch('nee_client.history_store.ROOT',Path(self.temp.name)/'dat');self.storage.start();self.logs=[];self.calls=[];self.readers=[];self.range_limit=None;self.failed=False;self.header_hash=BLOCK
 def tearDown(self):
  for r in self.readers:r.close()
  self.storage.stop();self.rate.stop();self.base.stop();self.temp.cleanup()
 def response(self,request):
  self.assertEqual(request.url.host,'rpc.example');self.assertNotIn('authorization',request.headers);self.assertFalse(request.url.query)
  q=json.loads(request.content);method=q['method'];params=q['params'];self.calls.append((method,params))
  if self.failed:return httpx.Response(403)
  if method=='eth_chainId':result='0x89'
  elif method=='eth_getBlockByNumber':result={'number':hex(HEIGHT if params[0]=='finalized' else int(params[0],16)),'hash':self.header_hash,'timestamp':hex(NOW-(HEIGHT-(HEIGHT if params[0]=='finalized' else int(params[0],16)))*2)}
  elif method=='eth_call':result='0x12'
  elif method=='eth_getLogs':
   f=params[0];start=int(f['fromBlock'],16);end=int(f['toBlock'],16)
   if self.range_limit and end-start+1>self.range_limit:return httpx.Response(200,json={'id':1,'error':{'code':-32602,'message':'block range too large'}})
   result=[copy.deepcopy(l) for l in self.logs if l['address'].lower()==f['address'].lower() and start<=int(l['blockNumber'],16)<=end and all(topic is None or topic.lower()==l['topics'][i].lower() for i,topic in enumerate(f['topics']))]
  else:raise AssertionError(method)
  return httpx.Response(200,json={'jsonrpc':'2.0','id':1,'result':result})
 def reader(self,response=None):
  r=HistoryReader('polygon',{'address':base.POL,'rpc':'https://rpc.example'},rpc_transport=httpx.MockTransport(response or self.response));self.readers.append(r);return r
 def test_native_pol_and_ntt_from_configured_rpc_without_loading_any_api_key(self):
  p=model.BASE/'external/polygon';p.mkdir(parents=True);(p/'etherscan-api.dpapi').write_bytes(b'corrupt old API credential');(p/'history-api.dpapi').write_bytes(b'corrupt old blockscout credential')
  self.logs=[log(),log('POL',amount=1000000000000000001,index=2)];v=self.reader().refresh()
  self.assertEqual({x['asset'] for x in v['items']},{'POL','NTT'});self.assertEqual(v['items'][0]['amount'],'1.000000000000000001');self.assertEqual(v['items'][1]['amount'],'0.009007199254740993');self.assertIn(v['status'],('ok','partial'));self.assertNotIn('API',v['note']);self.assertTrue((p/'etherscan-api.dpapi').exists());self.assertIn('エクスプローラー',v['note'])
  logs=[p[0] for m,p in self.calls if m=='eth_getLogs'];self.assertTrue(any(f['address']==POL_NATIVE for f in logs));self.assertTrue(all(f['toBlock']==hex(HEIGHT) for f in logs[:4]));self.assertTrue(all(p[0]=='finalized' or type(p[0]) is str and p[0].startswith('0x') for m,p in self.calls if m=='eth_getBlockByNumber'))
 def test_two_rows_return_without_searching_for_ten_forever_and_cache_reuses_ids(self):
  self.logs=[log(),log('POL',index=2)];first=self.reader().refresh();second=self.reader().refresh();self.assertEqual(first['items'],second['items']);self.assertEqual(len(second['items']),2);self.assertLessEqual(second['scope']['log_calls'],MAX_LOG_CALLS);self.assertGreater(second['scope']['from_height'],0);self.assertEqual(load_cache('polygon',self.readers[-1].profile)['items'],second['items'])
 def test_ten_rows_stop_after_newest_window_and_self_queries_do_not_duplicate(self):
  self.logs=[log(source=base.POL,dest=base.POL,index=i,amount=i+1) for i in range(12)];v=self.reader().refresh();self.assertEqual(len(v['items']),10);self.assertLessEqual(v['scope']['log_calls'],28);self.assertTrue(all(x['direction']=='self' for x in v['items']));self.assertEqual(len({x['id'] for x in v['items']}),10)
 def test_provider_range_limit_reduces_query_span_without_unbounded_retries(self):
  self.range_limit=512;self.logs=[log()];v=self.reader().refresh();queries=[p[0] for m,p in self.calls if m=='eth_getLogs'];self.assertEqual(len(v['items']),1);self.assertLessEqual(len(queries),MAX_LOG_CALLS);self.assertTrue(any(int(f['toBlock'],16)-int(f['fromBlock'],16)+1<=512 for f in queries));self.assertGreater(v['scope']['from_height'],0)
 def test_unrelated_token_removed_fee_wrong_hash_and_malformed_amount_are_not_transfers(self):
  for change in ({'address':'0x'+'f'*40},{'data':'0x1'},{'blockNumber':hex(HEIGHT+1)},{'topics':['0x'+'0'*64]+log()['topics'][1:]},{'blockHash':'bad'}):
   with self.assertRaises(CoreError):parse_polygon_log({**log(),**change},base.POL,'NTT',HEIGHT-100,HEIGHT,18)
  self.assertIsNone(parse_polygon_log({**log(),'removed':True},base.POL,'NTT',0,HEIGHT,18))
  fee=log('POL');fee['topics'][0]='0x4dfe1bbbcf077ddc3e01291eea2d5c70c2b422b415d95645b9adcfd678cb1d63'
  with self.assertRaises(CoreError):parse_polygon_log(fee,base.POL,'POL',0,HEIGHT,18)
  self.logs=[log()];self.header_hash='0x'+'e'*64
  with self.assertRaises(CoreError):self.reader().refresh()
 def test_wrong_chain_denied_and_cancel_do_not_become_successful_empty_history(self):
  self.failed=True
  with self.assertRaises(CoreError):self.reader().refresh()
  self.failed=False
  with self.assertRaises(CoreError) as e:self.reader(lambda _:httpx.Response(200,json={'id':1,'result':'0x1'})).refresh()
  self.assertEqual(e.exception.code,'WRONG_CHAIN')
  r=self.reader();r.cancel.set()
  with self.assertRaises(CoreError) as e:r.refresh()
  self.assertEqual(e.exception.code,'HISTORY_CANCELLED')
 def test_failed_scan_retains_cached_rows_and_cache_cannot_cross_addresses(self):
  self.logs=[log()];r=self.reader();v=r.refresh();self.failed=True
  with self.assertRaises(CoreError):self.reader().refresh()
  self.assertEqual(load_cache('polygon',r.profile)['items'],v['items']);self.assertNotEqual(cache_path('polygon',r.profile),cache_path('polygon',{**r.profile,'address':base.POTHER}))
 def test_failed_ntt_query_does_not_prevent_available_pol_rows(self):
  self.logs=[log('POL')]
  def reply(request):
   q=json.loads(request.content)
   if q['method']=='eth_getLogs' and q['params'][0]['address']==NTT:return httpx.Response(400,json={'error':{'message':'provider rejected NTT history'}})
   return self.response(request)
  v=self.reader(reply).refresh();self.assertEqual(len(v['items']),1);self.assertEqual(v['items'][0]['asset'],'POL');self.assertEqual(v['status'],'partial')
 def test_single_block_only_rpc_still_returns_available_rows_within_budget(self):
  self.range_limit=1;self.logs=[log()];v=self.reader().refresh();self.assertEqual(len(v['items']),1);self.assertLessEqual(v['scope']['log_calls'],MAX_LOG_CALLS)
 def test_solana_rows_older_than_week_are_not_loaded_or_fetched(self):
  calls=[];old=NOW-3*366*86400
  def reply(request):
   q=json.loads(request.content);m=q['method'];calls.append(m)
   if m=='getSlot':result=100
   elif m=='getFirstAvailableBlock':result=1
   elif m=='getBlockTime':result=NOW if q['params'][0]==100 else old
   elif m=='getTokenAccountsByOwner':result={'value':[]}
   elif m=='getSignaturesForAddress':result=[{'signature':base.solana_wallet.b58encode(bytes([n+1])*64),'err':None,'slot':17,'blockTime':old-n} for n in range(20)]
   else:
    sig=q['params'][0];result=base.transaction(True);result['transaction']['signatures']=[sig];result['blockTime']=old
   return httpx.Response(200,json={'id':1,'result':result})
  r=HistoryReader('solana',{'address':base.SOL,'rpc':'https://rpc.example'},rpc_transport=httpx.MockTransport(reply));self.readers.append(r);v=r.refresh()
  self.assertEqual(v['items'],[]);self.assertEqual(calls.count('getTransaction'),0)

class Gui065Tests(unittest.TestCase):
 setUpClass=classmethod(base.Gui064Tests.setUpClass.__func__);setUp=base.Gui064Tests.setUp;tearDown=base.Gui064Tests.tearDown;wait=base.Gui064Tests.wait;invoke=base.Gui064Tests.invoke;setup_pol=base.Gui064Tests.setup_pol;dialog=base.Gui064Tests.dialog
 def test_polygon_settings_no_longer_requires_history_api_key(self):
        self.setup_pol();self.w.external_settings('polygon');self.assertIsNone(self.w.sheet.findChild(QPushButton,'polygon-history-settings'));text='\n'.join(w.text() for w in self.w.sheet.findChildren(QLabel));self.assertIn('APIキーの追加設定は不要',text)

class Settings065Tests(unittest.TestCase):
 def test_only_old_defaults_migrate_without_changing_wallet_metadata(self):
  with tempfile.TemporaryDirectory() as d,patch.object(model,'BASE',Path(d)):
   for url in ('https://polygon.drpc.org','https://polygon.drpc.org/','https://polygon-rpc.com/','https://private-rpc.example'):
    s=model.defaults();s['external']['polygon'].update(rpc=url,address=base.POL,accounts=[base.POL],selected_account=0,key_id='a'*64);model.save_settings(s);loaded=model.load_settings()['external']['polygon']
    self.assertEqual(loaded['rpc'],url if url=='https://private-rpc.example' else 'https://polygon-bor-rpc.publicnode.com');self.assertEqual((loaded['address'],loaded['accounts'],loaded['key_id']),(base.POL,[base.POL],'a'*64))
