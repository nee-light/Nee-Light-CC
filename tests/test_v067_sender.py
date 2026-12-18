"""No live transfers: actual SDK signatures against constrained RPC fixtures."""
import base64,copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/"src"),str(ROOT/"vendor")]
import httpx
from nee_core.protocol import CoreError
from nee_client import model,polygon_wallet,solana_wallet
from nee_client.external import NTT,NEET
from nee_client.external_sender import Sender,amount_units,polygon_address,SOL_GENESIS,SYSTEM
from Crypto.Hash import keccak

class Sender067Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.patches=[patch.object(model,'BASE',Path(self.temp.name)),patch.object(model.windows_crypto,'protect',side_effect=lambda b:b'test:'+b),patch.object(model.windows_crypto,'unprotect',side_effect=lambda b:b[5:])]
  for p in self.patches:p.start()
  self.calls=[];self.send_fail=False;self.confirmed=True;self.native=10**21;self.bad_sim=False;self.bad_genesis=False;self.ata_missing=False;self.base_fee=10**9;self.destination_account=None;self.recipient_lookup_fail=False
  self.pol=polygon_wallet.from_private('1'.rjust(64,'0'));self.pol_to=polygon_wallet.from_private('2'.rjust(64,'0'))['address'];polygon_wallet.save(self.pol,'sign-password')
  seed=bytes([9])*32;self.sol=solana_wallet.from_private(solana_wallet.b58encode(seed+solana_wallet.public(seed)));self.sol_to=solana_wallet.b58encode(solana_wallet.public(bytes([10])*32));solana_wallet.save(self.sol,'sign-password');self.readers=[]
 def tearDown(self):
  for r in self.readers:r.close()
  for p in reversed(self.patches):p.stop()
  self.temp.cleanup()
 def sender(self,chain):
  profile={'address':self.pol['address'] if chain=='polygon' else self.sol['address'],'rpc':'https://rpc.example','selected_account':0};r=Sender(chain,profile,httpx.MockTransport(self.reply));self.readers.append(r);self.current=r;return r
 def reply(self,request):
  q=json.loads(request.content);m=q['method'];p=q['params'];self.calls.append((m,p))
  if m=='eth_chainId':v='0x89'
  elif m=='eth_getBalance':v=hex(self.native if p[0].lower()==self.pol['address'].lower() else 0)
  elif m=='eth_getCode':v='0x'
  elif m=='eth_getTransactionCount':v='0x0'
  elif m=='eth_call':v=hex(18) if p[0]['data']=='0x313ce567' else hex(10**25) if p[0]['data'].startswith('0x70a08231') else '0x'+'0'*63+'1' if p[0]['data'].startswith('0xa9059cbb') else '0x'
  elif m=='eth_estimateGas':v=hex(65000 if p[0]['data']!='0x' else 21000)
  elif m=='eth_getBlockByNumber':v={'number':hex(100),'baseFeePerGas':hex(self.base_fee)}
  elif m=='eth_maxPriorityFeePerGas':v=hex(10**9)
  elif m=='eth_sendRawTransaction':
   self.assertTrue(self.current.path.exists());raw=bytes.fromhex(p[0][2:]);v='0x'+keccak.new(digest_bits=256,data=raw).hexdigest()
   if self.send_fail:return httpx.Response(503)
  elif m=='eth_getTransactionReceipt':v={'transactionHash':p[0],'blockNumber':hex(100),'status':'0x1'} if self.confirmed else None
  elif m=='getGenesisHash':v='wrong-chain' if self.bad_genesis else SOL_GENESIS
  elif m=='getBalance':v={'value':min(self.native,10**11)}
  elif m=='getAccountInfo':
   from solders.pubkey import Pubkey
   from spl.token.instructions import get_associated_token_address
   program='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb';dest=str(get_associated_token_address(Pubkey.from_string(self.sol_to),Pubkey.from_string(NEET),Pubkey.from_string(program)))
   if p[0]==self.sol_to and self.recipient_lookup_fail:return httpx.Response(503)
   if p[0]==self.sol_to:a=self.destination_account
   elif p[0]==NEET:a={'owner':program,'executable':False,'data':{'parsed':{'type':'mint','info':{'decimals':6,'isInitialized':True,'extensions':[{'extension':'metadataPointer'},{'extension':'tokenMetadata'}]}}}}
   elif p[0]==dest and not self.ata_missing:a={'owner':program,'executable':False,'data':{'parsed':{'type':'account','info':{'mint':NEET,'owner':self.sol_to,'state':'initialized','tokenAmount':{'decimals':6,'amount':'0'}}}}}
   else:a=None
   v={'value':a}
  elif m=='getTokenAccountsByOwner':
   from solders.pubkey import Pubkey
   from spl.token.instructions import get_associated_token_address
   program='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb';source=str(get_associated_token_address(Pubkey.from_string(self.sol['address']),Pubkey.from_string(NEET),Pubkey.from_string(program)))
   v={'value':[{'pubkey':source,'account':{'owner':program,'data':{'parsed':{'info':{'owner':self.sol['address'],'mint':NEET,'state':'initialized','tokenAmount':{'decimals':6,'amount':'1000000'}}}}}}]}
  elif m=='getLatestBlockhash':
   from solders.hash import Hash
   v={'value':{'blockhash':str(Hash.from_bytes(bytes([7])*32)),'lastValidBlockHeight':1000}}
  elif m=='getFeeForMessage':v={'value':5000}
  elif m=='getMinimumBalanceForRentExemption':v=2074080
  elif m=='simulateTransaction':
   from solders.transaction import Transaction
   tx=Transaction.from_bytes(base64.b64decode(p[0]));self.assertLessEqual(len(bytes(tx)),1232)
   if p[1]['sigVerify']:tx.verify()
   v={'value':{'err':{'InstructionError':[0,'failed']} if self.bad_sim else None}}
  elif m=='isBlockhashValid':v={'value':True}
  elif m=='sendTransaction':
   from solders.transaction import Transaction
   tx=Transaction.from_bytes(base64.b64decode(p[0]));tx.verify();self.assertTrue(self.current.path.exists());v=str(tx.signatures[0])
   if self.send_fail:return httpx.Response(503)
  elif m=='getSignatureStatuses':v={'value':[{'slot':100,'confirmationStatus':'finalized','err':None} if self.confirmed else None]}
  elif m=='getBlockHeight':v=100
  else:raise AssertionError(m)
  return httpx.Response(200,json={'jsonrpc':'2.0','id':1,'result':v})
 def test_exact_amounts_checksum_invalid_and_wrong_network(self):
  self.assertEqual(amount_units('0.100000000000000001',18),100000000000000001)
  for value in ('1e3','NaN','-1','0','0.0000001'):
   with self.assertRaises(CoreError):amount_units(value,6)
  good=self.pol_to;bad=list(good)
  for i in range(2,len(bad)):
   if bad[i].isalpha():bad[i]=bad[i].swapcase();break
  with self.assertRaises(CoreError):polygon_address(''.join(bad))
  self.assertEqual(polygon_address(good.lower()),good)
  s=self.sender('solana');self.bad_genesis=True
  with self.assertRaises(CoreError) as found:s.quote('SOL',self.sol_to,'0.01')
  self.assertEqual(found.exception.code,'WRONG_CHAIN')
 def test_zero_fee_balance_stops_before_signing_or_broadcast(self):
  self.native=0
  for chain,asset,to in [('polygon','POL',self.pol_to),('solana','SOL',self.sol_to)]:
   s=self.sender(chain)
   with self.assertRaises(CoreError) as found:s.fee_check()
   self.assertEqual(found.exception.code,'EXTERNAL_FEE_INSUFFICIENT');self.assertFalse(s.path.exists())
  self.assertFalse(any(m in ('sendTransaction','eth_sendRawTransaction') for m,p in self.calls))
 def test_polygon_native_and_token_real_signatures_and_no_plain_secrets(self):
  for asset in ('POL','NTT'):
   s=self.sender('polygon');review=s.quote(asset,self.pol_to,'0.100000000000000001');self.assertTrue(review['notice']);self.confirmed=False
   result=s.submit(review,'sign-password');self.assertEqual(result['state'],'UNCONFIRMED');self.assertTrue(s.path.exists());text=s.path.read_text(encoding='utf-8');self.assertNotIn('sign-password',text);self.assertNotIn(self.pol['private'],text)
   with patch.object(s,'unlock',side_effect=AssertionError('duplicate signing')):s.submit(review,'unused-password')
   self.confirmed=True;self.assertEqual(s.status()['state'],'COMMITTED');self.assertFalse(s.path.exists())
 def test_lost_post_reply_recovers_same_signed_transaction_without_resigning(self):
  s=self.sender('polygon');review=s.quote('NTT',self.pol_to,'0.1');self.send_fail=True;self.confirmed=False
  self.assertEqual(s.submit(review,'sign-password')['rpc_warning'],'EXTERNAL_RPC_FAILED')
  first=json.loads(s.path.read_text(encoding='utf-8'))['raw'];self.send_fail=False
  with patch.object(s,'unlock',side_effect=AssertionError('must not re-sign')):self.assertEqual(s.resume()['state'],'UNCONFIRMED')
  sent=[p[0] for m,p in self.calls if m=='eth_sendRawTransaction'];self.assertEqual(sent,[first,first]);self.confirmed=True;self.assertEqual(s.status()['state'],'COMMITTED')
 def test_review_tamper_wrong_password_and_fee_shortage_never_broadcast(self):
  s=self.sender('polygon');review=s.quote('POL',self.pol_to,'0.1');bad=copy.deepcopy(review);bad['units']='2'
  for value,password in [(bad,'sign-password'),(review,'wrong-password')]:
   with self.assertRaises(CoreError):s.submit(value,password)
  self.native=10**17
  with self.assertRaises(CoreError) as found:s.quote('POL',self.pol_to,'0.1')
  self.assertEqual(found.exception.code,'EXTERNAL_FEE_INSUFFICIENT');self.assertFalse(any(m=='eth_sendRawTransaction' for m,p in self.calls))
 def test_balance_recheck_covers_reviewed_fee_cap_before_unlock(self):
  s=self.sender('polygon');review=s.quote('POL',self.pol_to,'0.1');self.base_fee=1;self.native=int(review['units'])+int(review['fee'])-1
  with patch.object(s,'unlock',side_effect=AssertionError('must stop before unlock')):
   with self.assertRaises(CoreError) as found:s.submit(review,'sign-password')
  self.assertEqual(found.exception.code,'EXTERNAL_FEE_INSUFFICIENT');self.assertFalse(s.path.exists())
 def test_solana_sol_and_token2022_real_signed_transactions_and_new_ata_rent(self):
  for asset in ('SOL','NEET'):
   s=self.sender('solana');self.ata_missing=True;review=s.quote(asset,self.sol_to,'0.1');self.assertTrue(review['notice']);self.assertEqual(review['rent'],'2074080' if asset=='NEET' else '0');result=s.submit(review,'sign-password');self.assertEqual(result['state'],'COMMITTED');self.assertFalse(s.path.exists())
  self.assertEqual(sum(m=='sendTransaction' for m,p in self.calls),2)
 def test_simulation_failure_and_mint_as_sol_recipient_are_rejected(self):
  s=self.sender('solana');self.bad_sim=True
  with self.assertRaises(CoreError) as found:s.quote('SOL',self.sol_to,'0.1')
  self.assertEqual(found.exception.code,'EXTERNAL_PREFLIGHT_FAILED')
  with self.assertRaises(CoreError):s.quote('SOL',NEET,'0.1')
  self.bad_sim=False;self.destination_account={'owner':SYSTEM,'executable':True}
  with self.assertRaises(CoreError) as found:s.quote('SOL',self.sol_to,'0.1')
  self.assertEqual(found.exception.code,'RECIPIENT_UNSUPPORTED')
  self.destination_account={'owner':'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb','executable':False,'data':{'parsed':{'type':'account','info':{'mint':SYSTEM,'state':'initialized','owner':self.sol_to}}}}
  with self.assertRaises(CoreError) as found:s.quote('NEET',self.sol_to,'0.1')
  self.assertEqual(found.exception.code,'RECIPIENT_UNSUPPORTED');self.recipient_lookup_fail=True
  with self.assertRaises(CoreError) as found:s.quote('SOL',self.sol_to,'0.1')
  self.assertNotEqual(found.exception.code,'RECIPIENT_UNSUPPORTED');self.assertNotEqual(found.exception.code,'EXTERNAL_FEE_INSUFFICIENT')
  self.assertFalse(any(m=='sendTransaction' for m,p in self.calls))

if __name__=='__main__':unittest.main()
