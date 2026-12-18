"""Rebuild the original 077 bonus fanfare from its bundled score."""
import array,json,sys,tempfile,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'vendor')]
from nee_client.slot_sound import render_score
from nee_client.shared_assets import se_path

def main():
 score=json.loads((ROOT/'assets/sound/bonus-fanfare-077.json').read_text(encoding='utf-8'))
 target=Path(sys.argv[1]) if len(sys.argv)>1 else se_path(ROOT,'SE_006')
 with tempfile.TemporaryDirectory() as directory:
  mono=Path(directory)/'mono.wav';render_score(score,mono)
  with wave.open(str(mono),'rb') as f:pcm=array.array('h');pcm.frombytes(f.readframes(f.getnframes()))
  if sys.byteorder!='little':pcm.byteswap()
  stereo=array.array('h')
  for i,value in enumerate(pcm):
   half=round((value+pcm[min(i+1,len(pcm)-1)])/2);stereo.extend((value,value,half,half))
  if sys.byteorder!='little':stereo.byteswap()
  with wave.open(str(target),'wb') as f:f.setnchannels(2);f.setsampwidth(2);f.setframerate(32000);f.writeframes(stereo.tobytes())
 print(target)
if __name__=='__main__':main()
