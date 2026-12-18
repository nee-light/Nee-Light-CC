"""Recreate the two original 078 game cues from bundled scores."""
import array,json,sys,tempfile,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]
from nee_client.slot_sound import render_score
from nee_client.shared_assets import SLOT_SE,SE_FILES

def main():
 directory=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'assets/shared/se';directory.mkdir(parents=True,exist_ok=True)
 for name in ('cherry','coin_change'):
  score=json.loads((ROOT/'assets/sound'/(name+'-078.json')).read_text(encoding='utf-8'))
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'mono.wav';render_score(score,path)
   with wave.open(str(path),'rb') as f:mono=array.array('h');mono.frombytes(f.readframes(f.getnframes()))
   if sys.byteorder!='little':mono.byteswap()
   stereo=array.array('h')
   for i,value in enumerate(mono):half=round((value+mono[min(i+1,len(mono)-1)])/2);stereo.extend((value,value,half,half))
   if sys.byteorder!='little':stereo.byteswap()
   path=directory/SE_FILES[SLOT_SE[name]]
   with wave.open(str(path),'wb') as f:f.setnchannels(2);f.setsampwidth(2);f.setframerate(32000);f.writeframes(stereo.tobytes())
  print(path)
if __name__=='__main__':main()
