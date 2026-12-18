"""Reject optional-game implementation code in source and PyInstaller output."""
import ast,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FORBIDDEN=('nee_core.kuma_sim','nee_core.action_replay','ktgame','nee_client.kuma_engine','nee_client.kuma_ui','nee_client.kuma_sound','nee_client.kuma_assets','riichienv','_riichienv','nee_core.sanma_v1','nee_core.sanma_story')

def strings(value):
    if isinstance(value,str):yield value
    elif isinstance(value,(list,tuple)):
        for item in value:yield from strings(item)
    elif isinstance(value,dict):
        for item in value.items():yield from strings(item)

def check(analysis=None):
    assert not list((ROOT/'src/nee_client').glob('kuma*.py')),'Dedicated game modules in Client'
    assert not (ROOT/'vendor/nee_core/kuma_sim.py').exists(),'Server-only game simulator in Client'
    assert not (ROOT/'vendor/nee_core/action_replay.py').exists(),'Server-only replay verifier in Client'
    assert not (ROOT/'src/ktgame').exists(),'Game package inside Client'
    assert not (ROOT/'src/riichienv').exists(),'G04 engine inside Client'
    assert not (ROOT/'assets/shared/kuma_common').exists(),'Unsorted shared assets'
    if analysis:
        tree=ast.literal_eval(Path(analysis).read_text(encoding='utf-8'))
        bad=[]
        # Analysis also stores the explicit excluded-module names. Inspect
        # packed file/module records rather than treating exclusions as payload.
        def entries(v):
            if isinstance(v,(list,tuple)):
                if len(v)==3 and isinstance(v[0],str) and isinstance(v[1],str) and v[2] in ('PYMODULE','PYSOURCE','DATA','BINARY','EXTENSION'):yield v
                else:
                    for x in v:yield from entries(x)
        for text in strings(list(entries(tree))):
            normal=text.replace('\\','/')
            if any(text==name or text.startswith(name+'.') or '/'+name.replace('.','/')+'/' in normal or normal.endswith('/'+name.replace('.','/')+'.py') for name in FORBIDDEN) or '/_riichienv.' in normal:bad.append(text)
        assert not bad,'Optional game in frozen archive: '+repr(bad)
    print('Optional-game Client boundary: OK')

if __name__=='__main__':check(sys.argv[1] if len(sys.argv)>1 else None)
