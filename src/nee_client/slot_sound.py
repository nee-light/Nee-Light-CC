"""Small shared procedural sound bank; no NumPy, SoundFont or player download.

Score/soft lead profile match the approved material. PCM is generated once in a
background thread and cached, rather than adding recorded loops to the EXE.
"""
import array,hashlib,json,math,random,sys,wave,zlib,io,threading
from pathlib import Path
from PySide6.QtCore import QObject,QThread,Signal,QUrl
from .native_audio import Mixer
from .language import tr
from . import model
from .shared_assets import SLOT_SE
from .shared_sound import prepare_se,prepare_se_memory
from .diagnosis import event

SR=16000
_MEMORY={}
_MEMORY_LOCK=threading.Lock()

def voice(note,duration,ins,velocity):
 release={'rhodes':.24,'bell':.55,'bass':.07,'brass':.09,'lead':.1,'pluck':.16,'beep':.045,'softlead':.15,'spark':.25,'organ':.065,'synthbass':.09}.get(ins,.16)
 total=int((duration+release)*SR);out=array.array('f');frequency=440*2**((note-69)/12);rng=random.Random((note<<16)+velocity)
 profiles={'softlead':(.028,.16,.66,.28),'spark':(.012,.095,.10,.23),'organ':(.007,.06,.72,.21),'synthbass':(.006,.13,.4,.39),'bass':(.005,.22,.18,.4),'rhodes':(.006,.24,.36,.27),'brass':(.018,.1,.72,.22),'bell':(.003,.21,.14,.25),'beep':(.004,.1,.75,.28),'pluck':(.002,.045,.08,.22)}
 attack,decay,sustain,gain=profiles.get(ins,(.002,.1,1,.35));last_noise=0
 for i in range(total):
  t=i/SR;p=2*math.pi*frequency*t
  e=min(t/attack,1)*(sustain+(1-sustain)*math.exp(-max(0,t-attack)/decay))*max(0,min(1,(duration+release-t)/release))*min((total-i)/(.008*SR),1)
  if ins=='softlead':
   p+=.035*math.sin(2*math.pi*4.8*t)*min(1,t/.22);s=math.sin(p)+.045*math.sin(2*p)+.012*math.sin(3*p)
  elif ins=='spark':s=math.sin(p)+.045*math.sin(2*p)*math.exp(-t*12)
  elif ins=='organ':s=math.sin(p)+.29*math.sin(2*p)+.15*math.sin(3*p)+.09*math.sin(4*p)
  elif ins in ('bass','synthbass'):s=math.sin(p)+(.31 if ins=='synthbass' else .25)*math.sin(2*p)+.1*math.sin(3*p)
  elif ins=='rhodes':s=math.sin(p+1.7*math.exp(-t*10)*math.sin(2*p))+.16*math.sin(3*p)*math.exp(-t*8)
  elif ins in ('brass','lead'):s=sum(math.sin(k*p)/k**1.55 for k in range(1,8))
  elif ins=='bell':s=math.sin(p+2.2*math.exp(-t*10)*math.sin(2.001*p))+.18*math.sin(3.99*p)*math.exp(-t*7)
  elif ins=='beep':s=math.sin(p)+.10*math.sin(2*p)
  elif ins=='pluck':s=math.sin(p)+.3*math.sin(2*p)+.12*math.sin(3*p)
  elif ins=='kick':s=math.sin(2*math.pi*(44*t+70*(1-math.exp(-t*24))/24))*math.exp(-t*13)+rng.gauss(0,.18)*math.exp(-t*180);gain=.62
  elif ins in ('snare','clack'):
   noise=rng.gauss(0,.7);hp=noise-last_noise*.7;last_noise=noise;s=hp*math.exp(-t*(24 if ins=='snare' else 55))+.4*math.sin(2*math.pi*(180 if ins=='snare' else 640)*t)*math.exp(-t*30);gain=.32 if ins=='snare' else .52
  elif ins in ('hat','ride','crash'):
   noise=rng.gauss(0,.7);hp=noise-last_noise*.8;last_noise=noise;s=hp*math.exp(-t*{'hat':60,'ride':24,'crash':5}[ins]);gain=.23
  elif ins=='tom':s=math.sin(p+1.1*(1-math.exp(-t*20)))*math.exp(-t*19);gain=.43
  elif ins=='spring':s=math.sin(2*math.pi*(90*t+17*math.sin(2*math.pi*12*t)))*math.exp(-t*12);gain=.24
  else:s=math.sin(p)
  out.append(s*e*gain*velocity/100)
 return out

def render_score(score,path,loop=False,cancel=lambda:False):
 n=round(score['beats']*60/score['bpm']*SR)+(0 if loop else SR);mix=array.array('f',[0])*n;cache={}
 for start,duration,note,velocity,ins,pan in score['events']:
  if cancel():return False
  key=(note,duration,velocity,ins)
  if key not in cache:cache[key]=voice(note,duration/480*60/score['bpm'],ins,velocity)
  signal=cache[key];offset=round(start/480*60/score['bpm']*SR)
  for i,sample in enumerate(signal):
   idx=offset+i
   if loop:idx%=n
   if idx<n:mix[idx]+=sample
 peak=max(abs(x) for x in mix) or 1;rms=math.sqrt(sum(x*x for x in mix)/n) or 1;gain=min(.87/peak,(.12555 if loop else .19)/rms)
 pcm=array.array('h',(int(max(-.95,min(.95,x*gain))*32767) for x in mix))
 if sys.byteorder!='little':pcm.byteswap()
 if path is None:
  output=io.BytesIO()
  with wave.open(output,'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(SR);f.writeframes(pcm.tobytes())
  return output.getvalue()
 temporary=path.with_suffix('.new.wav')
 with wave.open(str(temporary),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(SR);f.writeframes(pcm.tobytes())
 temporary.replace(path);return True

class Renderer(QThread):
 ready=Signal(dict);failed=Signal()
 def __init__(self,root):super().__init__();self.root=root
 def run(self):
  try:
   raw=(self.root/'assets/sound/sound_bank.json.z').read_bytes();bank=json.loads(zlib.decompress(raw));key=hashlib.sha256(raw+b'qt-soft-mono-v2-approved-se').hexdigest()[:16]
   from .cache_cleanup import cleanup_audio
   cleanup_audio()
   while not _MEMORY_LOCK.acquire(timeout=.05):
    if self.isInterruptionRequested():return
   try:
    if key in _MEMORY:paths=dict(_MEMORY[key])
    else:
     pcm=render_score(bank['normal'],None,True,self.isInterruptionRequested)
     if not pcm:return
     effects=prepare_se_memory(self.root,self.isInterruptionRequested)
     if effects is None:return
     paths={'normal':pcm,'bonus':pcm,**effects,**{name:effects[ident] for name,ident in SLOT_SE.items()}}
     _MEMORY.clear();_MEMORY[key]=paths
   finally:_MEMORY_LOCK.release()
   self.ready.emit(paths)
  except Exception:self.failed.emit();event('game_sound_failed',game_id='1')

class GameSound(QObject):
 status=Signal(str)
 changed=Signal(bool,int)
 def __init__(self,root,settings,parent=None):
  super().__init__(parent);self.root=root;self.enabled=settings.get('enabled',False);self.volume=max(0,min(100,settings.get('volume',50)));self.effects={};self.renderer=None;self.mode='normal';self.closed=False;self.mixer=Mixer(lambda:self.status.emit(tr('サウンド出力を確認できません。')));self.mixer.start();self.mixer.configure(self.enabled,self.volume)
  if self.enabled:self.prepare()
 def prepare(self):
  if self.renderer or self.effects or self.closed:return
  self.renderer=Renderer(self.root);self.renderer.ready.connect(self.ready);self.renderer.failed.connect(lambda:self.status.emit(tr('サウンドを準備できませんでした。')));self.renderer.finished.connect(self.finished);self.renderer.start()
 def finished(self):
  if self.renderer:self.renderer.deleteLater();self.renderer=None
 def ready(self,paths):
  if self.closed:return
  self.effects=paths;self.mixer.load(paths);self.mixer.configure(self.enabled,self.volume);self.mixer.bgm(self.mode)
 def settings(self,enabled,volume):
  self.enabled=enabled;self.volume=max(0,min(100,volume))
  self.mixer.configure(enabled,self.volume)
  if enabled:self.prepare()
  self.changed.emit(self.enabled,self.volume)
 def bgm(self,name,force=False):
  # One continuous A track, including entry/exit of BONUS TIME.
  name='normal' if name=='bonus' else name
  self.mode=name;self.mixer.bgm(name)
 def se(self,name):
  if self.enabled:self.mixer.se(name)
 def close(self):
  self.closed=True
  self.mixer.close()
  if self.renderer:self.renderer.requestInterruption();self.renderer.wait()
  self.effects.clear()
  from .cache_cleanup import cleanup_audio
  cleanup_audio()
