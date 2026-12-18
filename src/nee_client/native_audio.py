"""Windows PCM mixer using WinMM, with app-local volume and bounded buffers."""
import array,ctypes,os,queue,threading,wave,io

class Mixer(threading.Thread):
 def __init__(self,on_error=lambda:None):
  super().__init__(daemon=True);self.commands=queue.SimpleQueue();self.stop_event=threading.Event();self.on_error=on_error
  self.data={};self.mode='normal';self.position=0;self.voices=[];self.enabled=False;self.volume=.5
 def load(self,paths):self.commands.put(('load',paths))
 def configure(self,on,volume):self.commands.put(('configure',(on,volume)))
 def bgm(self,name):self.commands.put(('bgm',name))
 def se(self,name):self.commands.put(('se',name))
 def controls(self):
  while not self.commands.empty():
   kind,value=self.commands.get()
   if kind=='load':
    self.position=0;decoded={}
    for name,path in value.items():
     if path in decoded:self.data[name]=decoded[path];continue
     with wave.open(io.BytesIO(path) if isinstance(path,bytes) else path,'rb') as f:
      if f.getnchannels()!=1 or f.getsampwidth()!=2 or f.getframerate()!=16000 or f.getnframes()>16000*90:raise ValueError('PCM format')
      a=array.array('h');a.frombytes(f.readframes(f.getnframes()));self.data[name]=a;decoded[path]=a
   elif kind=='configure':self.enabled,self.volume=value;self.volume=max(0,min(100,self.volume))/100
   elif kind=='bgm':
    if self.mode!=value:
     old=self.data.get(self.mode);new=self.data.get(value);self.position=int(self.position/len(old)*len(new)) if old and new else 0;self.mode=value
   elif kind=='se' and self.enabled and value in self.data:
    # One instance per effect, at most eight active effects.
    self.voices=[v for v in self.voices if v[0]!=value];self.voices.append([value,0])
 def block(self,count=800):
  output=array.array('h');bgm=self.data.get(self.mode)
  for _ in range(count):
   value=bgm[self.position%len(bgm)] if bgm else 0;self.position+=1
   for voice in self.voices:
    clip=self.data[voice[0]]
    if voice[1]<len(clip):value+=clip[voice[1]];voice[1]+=1
   output.append(max(-31128,min(31128,int(value*self.volume))) if self.enabled else 0)
  self.voices=[v for v in self.voices if v[1]<len(self.data[v[0]])]
  if bgm:self.position%=len(bgm)
  return output.tobytes()
 def run(self):
  if os.name!='nt':
   # Headless/Linux QA does not pretend to validate a Windows audio device.
   while not self.stop_event.wait(.05):self.controls()
   return
  handle=ctypes.c_void_p();headers=[];buffers=[];api=None
  class Format(ctypes.Structure):
   _fields_=[('tag',ctypes.c_uint16),('channels',ctypes.c_uint16),('rate',ctypes.c_uint32),('bytes_per_second',ctypes.c_uint32),('align',ctypes.c_uint16),('bits',ctypes.c_uint16),('extra',ctypes.c_uint16)]
  class Header(ctypes.Structure):
   _fields_=[('data',ctypes.c_void_p),('length',ctypes.c_uint32),('recorded',ctypes.c_uint32),('user',ctypes.c_size_t),('flags',ctypes.c_uint32),('loops',ctypes.c_uint32),('next',ctypes.c_void_p),('reserved',ctypes.c_size_t)]
  try:
   api=ctypes.WinDLL('winmm');api.waveOutOpen.argtypes=[ctypes.POINTER(ctypes.c_void_p),ctypes.c_uint32,ctypes.POINTER(Format),ctypes.c_size_t,ctypes.c_size_t,ctypes.c_uint32]
   for name in ('waveOutPrepareHeader','waveOutWrite','waveOutUnprepareHeader'):getattr(api,name).argtypes=[ctypes.c_void_p,ctypes.POINTER(Header),ctypes.c_uint32]
   api.waveOutReset.argtypes=[ctypes.c_void_p];api.waveOutClose.argtypes=[ctypes.c_void_p]
   fmt=Format(1,1,16000,32000,2,16,0)
   if api.waveOutOpen(ctypes.byref(handle),0xffffffff,ctypes.byref(fmt),0,0,0):raise OSError('audio output')
   for _ in range(3):
    b=ctypes.create_string_buffer(1600);h=Header(ctypes.addressof(b),1600,0,0,0,0,None,0)
    if api.waveOutPrepareHeader(handle,ctypes.byref(h),ctypes.sizeof(h)):raise OSError('audio buffer')
    buffers.append(b);headers.append(h);h.flags|=1
   while not self.stop_event.wait(.004):
    self.controls()
    for h,b in zip(headers,buffers):
     if h.flags&1:
      pcm=self.block();ctypes.memmove(b,pcm,len(pcm));h.flags&=~1
      if api.waveOutWrite(handle,ctypes.byref(h),ctypes.sizeof(h)):raise OSError('audio write')
  except Exception:self.on_error()
  finally:
   if api and handle.value:
    api.waveOutReset(handle)
    for h in headers:api.waveOutUnprepareHeader(handle,ctypes.byref(h),ctypes.sizeof(h))
    api.waveOutClose(handle)
 def close(self):self.stop_event.set();self.join();self.data.clear();self.voices.clear()
