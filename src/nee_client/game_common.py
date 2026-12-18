"""Shared game sprites and numbered SE; no individual game rules."""
import hashlib
import json
import wave
from pathlib import Path

EXTRA_SE = {
 'SE_012':'SE_012_old_door_creak.wav','SE_013':'SE_013_title_don.wav',
 'SE_014':'SE_014_message_tick.wav','SE_015':'SE_015_gao.wav',
 'SE_016':'SE_016_finish_whistle.wav','SE_017':'SE_017_net_swish.wav',
 'SE_018':'SE_018_throw_pop.wav','SE_019':'SE_019_grass_rustle.wav',
 'SE_020':'SE_020_wood_bounce.wav','SE_021':'SE_021_dizzy_hit.wav',
 'SE_022':'SE_022_pink_faint.wav',
}

def validate(root):
 root=Path(root);base=root/'assets/shared/game_common'
 meta=json.loads((base/'catalog.json').read_text('utf-8'))
 expected={*EXTRA_SE.values(),'neeko_pixel_common_sheet_v01.png','neeko_frames.json'}
 if set(meta['files'])!=expected:raise ValueError('GAME_SHARED_SET')
 for name,digest in meta['files'].items():
  if hashlib.sha256((base/name).read_bytes()).hexdigest()!=digest:raise ValueError('GAME_SHARED_HASH:'+name)
 for name in EXTRA_SE.values():
  with wave.open(str(base/name),'rb') as w:
   if w.getsampwidth()!=2 or w.getnchannels() not in (1,2) or w.getframerate()!=44100 or not 0<w.getnframes()<44100*30:raise ValueError('GAME_SHARED_PCM')
 return {'se':len(EXTRA_SE),'pixel_neeko':1}
