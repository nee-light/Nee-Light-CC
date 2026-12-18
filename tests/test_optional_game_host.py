"""Signed optional code, separate-process lifecycle and public-only host IPC."""
import copy,importlib,json,os,sys,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication,QMainWindow
from nee_core.protocol import CoreError,digest
from nee_client import model
from nee_client.game_packages import PreviewPackages,BASE_URL,checked_manifest,cleanup,safe_relative,read_json,locked
from nee_client.game_module_loader import load
from nee_client.game_ipc import public_state,decode,encode,MAX_FRAME
from nee_client.game_usage import Lease

ROOT=Path(__file__).resolve().parents[1]
FIX=ROOT/'tests/fixtures/module_host'

class DeliveryFixture:
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.base=Path(self.temp.name);self.manager=PreviewPackages(ROOT,base=self.base/'app',environment='test');self.files={};self.requests=[]
  self.user_patch=patch.object(model,'BASE',self.base/'user');self.user_patch.start();real=httpx.Client
  def serve(request):
   self.requests.append((request.method,str(request.url)));raw=self.files.get(str(request.url));return httpx.Response(200 if raw else 404,content=raw or b'')
  self.network_patch=patch('nee_client.game_packages.httpx.Client',side_effect=lambda *a,**k:real(*a,**{**k,'transport':httpx.MockTransport(serve)}));self.network_patch.start();self.choose('initial')
 def tearDown(self):self.network_patch.stop();self.user_patch.stop();self.temp.cleanup()
 def choose(self,name):
  self.files.update({BASE_URL+'g02/'+p.name:p.read_bytes() for p in (FIX/name/'g02').iterdir() if p.is_file()})
 def install(self):
  self.manager.check('2');self.manager.install('2',self.manager.state('2')['manifest']);return self.manager.installed('2')

class ModuleDeliveryTests(DeliveryFixture,unittest.TestCase):
 def test_module_first_install_and_game_only_upgrade_without_client_change(self):
  before={p.name:p.read_bytes() for p in (ROOT/'src/nee_client').glob('*.py')}
  self.assertIsNone(self.manager.installed('2'));first=self.install();self.assertEqual(first['version'],'0.4.0')
  self.assertFalse(any(n.startswith('_nee_optional_') for n in sys.modules))
  self.choose('update');second=self.install();self.assertEqual(second['version'],'0.4.1');self.assertNotEqual(first['module_hash'],second['module_hash'])
  for package,label in ((first,'Module 0.4.0'),(second,'Module 0.4.1')):
   with patch.object(sys,'argv',[sys.argv[0],'--optional-game-host']):p,module,factory,handle=load(self.manager,'2',package['hash'])
   self.assertIn(label,(package['path']/'samplegame/entry.py').read_text(encoding='utf-8'));self.assertTrue(callable(factory));handle.close()
  cleanup(self.manager.base);self.assertFalse(first['path'].exists());self.assertTrue(second['path'].exists())
  self.assertEqual(before,{p.name:p.read_bytes() for p in (ROOT/'src/nee_client').glob('*.py')});self.assertEqual({m for m,_ in self.requests},{'GET'})
 def test_wallet_process_cannot_accidentally_import_downloaded_game(self):
  package=self.install()
  with self.assertRaises(CoreError) as e:load(self.manager,'2',package['hash'])
  self.assertEqual(e.exception.code,'GAME_HOST_REQUIRED')
 def test_changed_code_and_rewritten_inventory_are_rejected_before_import(self):
  package=self.install();p=package['path']/'samplegame/entry.py';p.write_text('raise RuntimeError("must not execute")',encoding='utf-8')
  metadata=read_json(package['path']/'installed.json');metadata['files']['samplegame/entry.py']=__import__('hashlib').sha256(p.read_bytes()).hexdigest();(package['path']/'installed.json').write_text(json.dumps(metadata),encoding='utf-8')
  with patch.object(sys,'argv',[sys.argv[0],'--optional-game-host']),self.assertRaises(CoreError):load(self.manager,'2',package['hash'])
 def test_unlisted_modules_never_enter_import_search_path(self):
  package=self.install();(package['path']/'samplegame/rogue.py').write_text('raise AssertionError("unlisted code")',encoding='utf-8')
  with patch.object(sys,'argv',[sys.argv[0],'--optional-game-host']):p,module,factory,handle=load(self.manager,'2',package['hash'])
  try:
   prefix=module.__name__.rsplit('.',1)[0]
   with self.assertRaises(ModuleNotFoundError):importlib.import_module(prefix+'.rogue')
  finally:handle.close()
 def test_old_build_changed_manifest_and_other_scope_are_rejected(self):
  signed=json.loads((FIX/'initial/g02/latest.json').read_bytes());keys=self.manager.keys()
  with patch('nee_client.game_packages.VERSION','0.8.3'),patch('nee_client.game_packages.BUILD',6),self.assertRaises(CoreError) as e:checked_manifest(signed,'2',keys)
  self.assertEqual(e.exception.code,'CLIENT_UPDATE_REQUIRED')
  bad=copy.deepcopy(signed);bad['body']['module_hash']='a'*64
  with self.assertRaises(CoreError):checked_manifest(bad,'2',keys)
  with self.assertRaises(CoreError):checked_manifest(signed,'3',keys)
  production=PreviewPackages(ROOT,base=self.base/'prod',environment='production')
  for app_id in ('2','8'):
   with self.assertRaises(CoreError):production.install(app_id,signed)
 def test_newer_client_version_accepts_prior_release_minimum_build(self):
  signed=json.loads((FIX/'initial/g02/latest.json').read_bytes())
  with patch('nee_client.game_packages.VERSION','0.8.4'),patch('nee_client.game_packages.BUILD',1):
   self.assertEqual(checked_manifest(signed,'2',self.manager.keys())['version'],'0.4.0')
 def test_python_files_require_explicit_executable_runtime(self):
  with self.assertRaises(CoreError):safe_relative('samplegame/entry.py')
  self.assertEqual(str(safe_relative('samplegame/entry.py',code=True)),'samplegame/entry.py')
  for name in ('../escape.py','C:/escape.py','x\\entry.py','entry.pyd','entry.exe'):
   with self.assertRaises(CoreError):safe_relative(name,code=True)
 def test_running_old_version_is_kept_then_reclaimed_after_release(self):
  first=self.install()
  with locked(first['path'].parent):lease=Lease(first['path'].parent,first['hash'])
  try:
   self.choose('update');second=self.install();cleanup(self.manager.base)
   self.assertTrue(first['path'].exists());self.assertTrue(second['path'].exists())
  finally:lease.close()
  cleanup(self.manager.base);self.assertFalse(first['path'].exists());self.assertTrue(second['path'].exists())
 def test_failed_upgrade_leaves_the_previous_game_and_no_stage(self):
  first=self.install();self.choose('update');self.manager.check('2');url=self.manager.state('2')['manifest']['body']['url'];self.files[url]=b'broken'
  with self.assertRaises(CoreError):self.manager.install('2',self.manager.state('2')['manifest'])
  self.assertEqual(self.manager.installed('2')['hash'],first['hash']);self.assertFalse(list(self.base.rglob('.stage-*')))

class BoundaryTests(unittest.TestCase):
 def test_no_game_specific_code_or_payload_is_in_client_runtime(self):
  self.assertFalse(list((ROOT/'src/nee_client').glob('kuma*.py')))
  self.assertFalse((ROOT/'src/ktgame').exists());self.assertFalse((ROOT/'assets/shared/kuma_common').exists())
  self.assertTrue((ROOT/'assets/shared/game_common/neeko_pixel_common_sheet_v01.png').exists())
  for p in (ROOT/'src/nee_client').glob('*.py'):
   text=p.read_text(encoding='utf-8');self.assertNotIn('from .kuma_',text,str(p));self.assertNotIn('from ktgame',text,str(p))
 def test_only_public_status_and_sound_cross_the_boundary(self):
  value=public_state({'state':'active','network':{'height':123,'balance':'4567','decimals':2,'code':'RUNNING','account':'private-account','seed':'SECRET_SEED','auth_token':'SECRET_TOKEN'}})
  self.assertEqual(set(value['network']),{'height','balance','decimals','code'});self.assertNotIn('SECRET',json.dumps(value))
  self.assertEqual(decode(encode({'kind':'network','value':value}).rstrip(b'\n'))['value'],value)
  with self.assertRaises(CoreError):decode(b'{"kind":"x","huge":"'+b'x'*MAX_FRAME+b'"}')
 def test_seven_rules_and_handoff_are_present_for_future_work(self):
  text=(ROOT/'docs/ADDITIONAL_GAME_RULES_JA.md').read_text(encoding='utf-8')
  for number in range(1,8):self.assertIn('| '+str(number)+' |',text)
  self.assertIn('ADDITIONAL_GAME_RULES_JA.md',(ROOT/'AGENTS.md').read_text(encoding='utf-8'))
  self.assertTrue((ROOT/'docs/HANDOFF_OPTIONAL_GAMES_JA.txt').is_file())

class ProcessTests(DeliveryFixture,unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def tearDown(self):
  if getattr(self,'page',None):self.page.stop_audio();self.page.deleteLater()
  if getattr(self,'owner',None):self.owner.close();self.owner.deleteLater()
  self.app.processEvents();super().tearDown()
 def wait(self,predicate,timeout=12):
  end=time.monotonic()+timeout
  while time.monotonic()<end:
   self.app.processEvents()
   if predicate():return
   time.sleep(.01)
  self.fail('Optional child did not reach expected state')
 def launch(self,wait_ready=True):
  from nee_client.game_process import ProcessGamePage
  self.owner=QMainWindow();self.owner.root=ROOT;self.owner.resize(960,720);self.owner.show();self.owner.returned=False
  settings=model.defaults();settings['sound']={'enabled':False,'volume':37}
  self.owner.controller=SimpleNamespace(settings=settings,environment='test',wallet='DO_NOT_SEND_WALLET',password='DO_NOT_SEND_PASSWORD')
  def end():
   self.owner.returned=True
   if self.page:self.page.stop_audio()
  self.owner.end_game=end
  self.page=ProcessGamePage(self.owner,{'app_id':'2'},self.install());self.sent=[];original=self.page.send
  def send(value):self.sent.append(value);return original(value)
  self.page.send=send
  if wait_ready:self.wait(lambda:self.page.ready or self.owner.returned);self.assertTrue(self.page.ready)
 def test_pending_return_shows_a_retry_control_and_never_claims_payment(self):
  self.launch();called=[];self.owner.retry_game_return=lambda:called.append(True)
  self.page.begin_close();self.page.update_state({'state':'return_pending'})
  self.assertTrue(self.owner.isVisible());self.assertFalse(self.page.return_check.isHidden());self.assertIn('精算を確認中',self.page.footer.text());self.page.return_check.click();self.assertEqual(called,[True])
 def test_real_child_starts_receives_public_status_and_returns_cleanly(self):
  self.launch();self.assertNotEqual(self.page.process.processId(),os.getpid());self.assertFalse(self.owner.isVisible())
  self.page.update_state({'state':'active','network':{'height':123,'balance':'4567','decimals':2,'code':'RUNNING','auth_token':'DO_NOT_SEND_TOKEN'}})
  text=json.dumps(self.sent);self.assertNotIn('DO_NOT_SEND',text);self.assertEqual({v['kind'] for v in self.sent},{'init','network'})
  self.page.stop_audio();self.assertEqual(self.page.process.state(),QProcess.NotRunning);self.assertTrue(self.owner.isVisible());self.assertFalse(list(self.manager.directory('2').glob('.use-*.lock')))
 def test_abnormal_child_exit_restores_client(self):
  self.launch();self.page.process.kill();self.wait(lambda:self.owner.returned)
  self.assertEqual(self.page.process.state(),QProcess.NotRunning);self.assertTrue(self.owner.isVisible())
 def test_unknown_financial_message_is_not_a_host_api(self):
  self.launch()
  # The same parser handles child data. No transfer/sign/HTTP command exists.
  self.page.buffer.extend(encode({'kind':'sign','seed':'attacker-data','amount':'100'}));self.page.read()
  self.wait(lambda:self.owner.returned);self.assertFalse(hasattr(self.owner.controller,'sign'));self.assertNotIn('DO_NOT_SEND',json.dumps(self.sent))

 def test_parent_channel_loss_closes_child_without_a_wallet_command(self):
  self.launch()
  self.owner.end_game=lambda:setattr(self.owner,'returned',True)
  self.page.connection.abort()
  self.wait(lambda:self.page.process.state()==QProcess.NotRunning)
  self.assertTrue(self.owner.returned)
 def test_child_sound_change_is_bounded_and_saved_by_parent(self):
  self.launch();self.page.buffer.extend(encode({'kind':'sound','value':{'enabled':True,'volume':13}}));self.page.read()
  self.assertEqual(self.owner.controller.settings['sound']['volume'],13);self.assertTrue(self.owner.controller.settings['sound']['enabled'])
  self.wait(lambda:any(v=={'kind':'sound','value':{'enabled':True,'volume':13}} for v in self.sent))
  self.assertEqual(self.sent[-1],{'kind':'sound','value':{'enabled':True,'volume':13}})
  self.assertNotIn('DO_NOT_SEND',json.dumps(self.sent))

 def test_close_during_startup_never_hides_wallet_or_leaves_child(self):
  self.launch(wait_ready=False);self.page.stop_audio();self.app.processEvents()
  self.assertFalse(self.page.ready);self.assertTrue(self.owner.isVisible())
  self.assertEqual(self.page.process.state(),QProcess.NotRunning)
  self.assertFalse(list(self.manager.directory('2').glob('.use-*.lock')))
