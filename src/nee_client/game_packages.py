"""Signed, bounded optional game packages. Executable modules run only in the child host.

The embedded publisher key is installed by the operator before distribution.
HTTPS is transport, never the trust root. A failed update keeps the old slot.
"""
import contextlib,hashlib,json,os,re,shutil,stat,sys,time,uuid,zipfile
from pathlib import Path,PurePosixPath
import httpx
from nee_core.protocol import require,canonical,decode,verify,write_json,digest,CoreError
from . import model,VERSION,BUILD
from .updater import version_tuple

BASE_URL='https://2jp.org/_nee-light-chain/app/'
RUNTIME='nee-ui-1'
BLANK_RUNTIME='nee-blank-1'
BLANK_MODULE_HASH=hashlib.sha256(b'nee-blank-1:test:2:no-transactions').hexdigest()
LOCAL_RUNTIME='nee-kuma-local-1'
LOCAL_MODULE_HASH=hashlib.sha256(b'nee-kuma-local-1:test:2:local-score-only:v1').hexdigest()
MODULE_RUNTIME='nee-python-widget-1'
HOST_API='nee-game-host-1'
ARCADE_API='nee-game-host-3'
STORY_API='nee-game-host-4'
BLACKJACK_API='nee-game-host-5'
from .quiz_link import API as QUIZ_API
from .norkanoid_link import API as NORKANOID_API
from .g08_link import API as G08_API
PAID_API='nee-game-host-2'
MAX_ZIP=64*1024*1024
MAX_EXPANDED=128*1024*1024
G08_MAX_PACKAGE_SIZE = 256 * 1024 * 1024
MAX_FILES=1024
SAFE_NAME=re.compile(r'[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*')
NATIVE_FILE=re.compile(r'native/[a-z_][a-z0-9_]*\.(?:cp312-win_amd64\.pyd|cpython-312-x86_64-linux-gnu\.so)')

def game_id(aid):
    require(type(aid) is str and re.fullmatch(r'[1-9][0-9]{0,5}',aid) and int(aid)>=2,'GAME_PACKAGE_ID')
    return 'g'+aid.zfill(2)

def package_size_limits(aid):
    if aid == '8':
        return G08_MAX_PACKAGE_SIZE, G08_MAX_PACKAGE_SIZE
    return MAX_ZIP, MAX_EXPANDED

def app_root():
    base=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else model.BASE
    return base/'app'

def owned_directory(path):
    require(not path.is_symlink(),'GAME_PACKAGE_PATH')
    path.mkdir(parents=True,exist_ok=True)
    require(path.resolve()==path.absolute(),'GAME_PACKAGE_PATH')
    return path

@contextlib.contextmanager
def locked(base):
    # A stable OS lock inode; no stale PID deletion or lock-file replacement.
    from .shared_sound import _cache_guard
    owned_directory(base)
    with _cache_guard(base,lambda:False):yield

def publisher_cache(profile,environment):
    require(profile and environment in ('test','production') and all(profile.get(k) for k in ('chain_id','core_public_key','genesis_hash')),'CORE_NOT_VERIFIED')
    return model.BASE/environment/'game-publishers'/(digest([profile[k] for k in ('chain_id','core_public_key','genesis_hash')])+'.json')

def accept_publishers(proof,profile,environment):
    from nee_core.protocol import check_envelope
    b=check_envelope(profile['core_public_key'],'game-publishers',proof)
    require(b.get('chain_id')==profile['chain_id'] and b.get('genesis_hash')==profile['genesis_hash'],'WRONG_CHAIN')
    require(type(b.get('revision')) is int and type(b.get('keys')) is dict and len(b['keys'])<=8 and type(b.get('timestamp')) is int and b.get('expires_at')==b['timestamp']+600,'GAME_PUBLISHER_INVALID')
    for ident,key in b['keys'].items():
        require(type(ident) is str and re.fullmatch('[a-zA-Z0-9_-]{1,48}',ident) and type(key) is str and re.fullmatch('[0-9a-f]{64}',key),'GAME_PUBLISHER_INVALID')
    path=publisher_cache(profile,environment)
    if path.exists():
        old=check_envelope(profile['core_public_key'],'game-publishers',read_json(path));require(b['revision']>=old['revision'],'GAME_MANIFEST_ROLLBACK')
    write_json(path,proof);return b['keys']

def trusted_keys(root,profile=None,environment=None,fresh=False):
    if profile:
        from nee_core.protocol import check_envelope
        proof=read_json(publisher_cache(profile,environment));b=check_envelope(profile['core_public_key'],'game-publishers',proof)
        require(b.get('chain_id')==profile['chain_id'] and b.get('genesis_hash')==profile['genesis_hash'],'WRONG_CHAIN')
        if fresh:require(b['timestamp']-300<=int(time.time())<b['expires_at'],'GAME_PUBLISHER_STALE')
        require(bool(b['keys']),'GAME_PUBLISHER_NOT_CONFIGURED');return b['keys']
    value=decode((Path(root)/'assets/games/publisher_keys.json').read_bytes())
    require(type(value) is dict and set(value)=={'keys'} and type(value['keys']) is dict,'GAME_PUBLISHER_NOT_CONFIGURED')
    require(value['keys'],'GAME_PUBLISHER_NOT_CONFIGURED')
    return value['keys']

def checked_manifest(signed,aid,keys,now=None,highest=0):
    now=int(time.time()) if now is None else now
    require(type(signed) is dict and set(signed)=={'body','signature','key_id'},'GAME_MANIFEST_INVALID')
    key=keys.get(signed['key_id']);require(type(key) is str,'GAME_PUBLISHER_UNTRUSTED')
    b=signed['body'];verify(key,'game-package',b,signed['signature'])
    require(type(b) is dict and set(b)-{'min_client_build','contract_hash'}=={'schema','app_id','version','serial','expires_at','size','sha256','url','min_client','runtime','shared_assets','module_hash','files_sha256'},'GAME_MANIFEST_INVALID')
    gid=game_id(aid)
    require(b['schema']==1 and b['app_id']==aid and b['runtime'] in (RUNTIME,BLANK_RUNTIME,LOCAL_RUNTIME,MODULE_RUNTIME),'GAME_RUNTIME_UNSUPPORTED')
    if hasattr(keys,'allows'):require(keys.allows(signed['key_id'],b),'GAME_PREVIEW_SCOPE')
    require(type(b['version']) is str and re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}',b['version']),'GAME_PACKAGE_VERSION')
    require(type(b['serial']) is int and highest<=b['serial']<=2**53 and b['serial']>0,'GAME_MANIFEST_ROLLBACK')
    require(type(b['expires_at']) is int and now<b['expires_at']<=now+366*86400,'GAME_MANIFEST_EXPIRED')
    max_zip, _ = package_size_limits(aid)
    require(type(b['size']) is int and 0<b['size']<=max_zip and type(b['sha256']) is str and re.fullmatch('[0-9a-f]{64}',b['sha256']),'GAME_PACKAGE_SIZE')
    require(type(b['module_hash']) is str and re.fullmatch('[0-9a-f]{64}',b['module_hash']),'GAME_MODULE_HASH')
    require(type(b['files_sha256']) is str and re.fullmatch('[0-9a-f]{64}',b['files_sha256']),'GAME_PACKAGE_HASH')
    require(b['url']==BASE_URL+gid+'/'+b['version']+'.zip','GAME_PACKAGE_URL')
    require(type(b['min_client']) is str and type(b['shared_assets']) is str,'GAME_MANIFEST_INVALID')
    require(version_tuple(b['min_client'])<=version_tuple(VERSION) and b['shared_assets']=='0.8.1','CLIENT_UPDATE_REQUIRED')
    if 'min_client_build' in b:
        require(type(b['min_client_build']) is int and b['min_client_build']>0,'GAME_MANIFEST_INVALID')
        require(version_tuple(VERSION)>version_tuple(b['min_client']) or BUILD>=b['min_client_build'],'CLIENT_UPDATE_REQUIRED')
    if 'contract_hash' in b:require(type(b['contract_hash']) is str and re.fullmatch('[0-9a-f]{64}',b['contract_hash']) and b.get('min_client_build',0)>=8,'GAME_MANIFEST_INVALID')
    return b

def read_json(path,limit=262144):
    require(not path.is_symlink() and path.stat().st_size<=limit,'GAME_PACKAGE_INVALID')
    return decode(path.read_bytes())

def ui_document(value):
    if type(value) is dict and value.get('runtime') in (LOCAL_RUNTIME,MODULE_RUNTIME):
        executable=value['runtime']==MODULE_RUNTIME
        expected={'runtime','app_id','version','module_hash','title','palette','assets','frames'}
        if executable:expected|={'api','entrypoint'}
        if executable and value.get('api')==PAID_API:expected|={'contract_hash','simulation'}
        require(set(value)==expected,'GAME_UI_INVALID')
        game_id(value['app_id'])
        require(type(value['module_hash']) is str and re.fullmatch('[0-9a-f]{64}',value['module_hash']),'GAME_MODULE_HASH')
        require(type(value['version']) is str and re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}',value['version']),'GAME_UI_INVALID')
        require(type(value['title']) is str and 1<=len(value['title'])<=120,'GAME_UI_INVALID')
        colors=value['palette'];require(type(colors) is dict and set(colors)=={'surface','bar','footer','ink'} and all(type(c) is str and re.fullmatch('#[0-9a-fA-F]{6}',c) for c in colors.values()),'GAME_UI_INVALID')
        if executable:
            require(value['api'] in (HOST_API,PAID_API,ARCADE_API,STORY_API,BLACKJACK_API,QUIZ_API,NORKANOID_API,G08_API,'nee-game-host-9'),'GAME_RUNTIME_UNSUPPORTED')
            require((value['api']==ARCADE_API)==(value['app_id']=='3'),'GAME_PREVIEW_SCOPE')
            require((value['api']==QUIZ_API)==(value['app_id']=='6'),'GAME_PREVIEW_SCOPE')
            require((value['api']==NORKANOID_API)==(value['app_id']=='7'),'GAME_PREVIEW_SCOPE')
            require((value['api']==G08_API)==(value['app_id']=='8'),'GAME_PREVIEW_SCOPE')
            require((value['api']=='nee-game-host-9')==(value['app_id']=='9'),'GAME_PREVIEW_SCOPE')
            if value['app_id']=='9':require(value['entrypoint']=='g09.entry:build','GAME_UI_INVALID')
            if value['app_id']=='8':
                require(value['entrypoint']=='g08.entry:build','GAME_UI_INVALID')
            require((value['api']==BLACKJACK_API)==(value['app_id']=='5'),'GAME_PREVIEW_SCOPE')
            if value['app_id']=='4':
                require(value['api'] in (HOST_API,STORY_API),'GAME_PREVIEW_SCOPE')
            else:
                require(value['api']!=STORY_API,'GAME_PREVIEW_SCOPE')
            require(type(value['entrypoint']) is str and re.fullmatch(r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*){0,7}:[a-z][a-z0-9_]*',value['entrypoint']),'GAME_UI_INVALID')
        if executable and value['api']==PAID_API:
            require(type(value['contract_hash']) is str and re.fullmatch('[0-9a-f]{64}',value['contract_hash']),'GAME_MODULE_HASH');safe_relative(value['simulation'],code=True)
        assets=value['assets'];require(type(assets) is dict and 1<=len(assets)<=128,'GAME_UI_INVALID')
        for key,path in assets.items():
            require(type(key) is str and re.fullmatch('[a-z][a-z0-9_]{0,63}',key),'GAME_UI_INVALID')
            safe_relative(path, quiz_media=value['app_id']=='6' and executable, norkanoid_media=value['app_id']=='7' and executable, g09_media=value['app_id']=='9' and executable, g08_media=value['app_id']=='8' and executable)
        frames=value['frames'];require(type(frames) is dict and set(frames)<=set(assets),'GAME_UI_INVALID')
        for name,rects in frames.items():
            require(type(rects) is list and 1<=len(rects)<=128 and Path(assets[name]).suffix.lower() in ('.png','.jpg','.jpeg'),'GAME_UI_INVALID')
            for rect in rects:
                require(type(rect) is list and len(rect)==4 and all(type(n) is int and 0<=n<=4096 for n in rect) and rect[2]>0 and rect[3]>0 and rect[0]+rect[2]<=4096 and rect[1]+rect[3]<=4096,'GAME_UI_INVALID')
        return value
    if type(value) is dict and value.get('runtime')==BLANK_RUNTIME:
        require(set(value)=={'runtime','app_id','version','module_hash','title','palette'},'GAME_UI_INVALID')
        require(value['app_id']=='2' and value['module_hash']==BLANK_MODULE_HASH,'GAME_UI_INVALID')
        require(type(value['version']) is str and re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}',value['version']),'GAME_UI_INVALID')
        require(type(value['title']) is str and 1<=len(value['title'])<=120,'GAME_UI_INVALID')
        colors=value['palette'];require(type(colors) is dict and set(colors)=={'surface','bar','footer','ink'},'GAME_UI_INVALID')
        require(all(type(c) is str and re.fullmatch('#[0-9a-fA-F]{6}',c) for c in colors.values()),'GAME_UI_INVALID')
        return value
    require(type(value) is dict and set(value)=={'runtime','app_id','version','module_hash','title','widgets','actions'},'GAME_UI_INVALID')
    game_id(value['app_id']);require(value['runtime']==RUNTIME and type(value['title']) is str and len(value['title'])<=120,'GAME_UI_INVALID')
    require(type(value['version']) is str and re.fullmatch(r'\d{1,6}\.\d{1,6}\.\d{1,6}',value['version']) and type(value['module_hash']) is str and re.fullmatch('[0-9a-f]{64}',value['module_hash']),'GAME_UI_INVALID')
    require(type(value['widgets']) is list and len(value['widgets'])<=64 and type(value['actions']) is list and 1<=len(value['actions'])<=16,'GAME_UI_INVALID')
    for a in value['actions']:
        require(type(a) is dict and {'id','text','data'}<=set(a)<={'id','text','data','se'} and type(a['id']) is str and re.fullmatch('[a-z][a-z0-9_.-]{0,31}',a['id']) and a['id'] not in ('close','expire','game.data') and type(a['text']) is str and len(a['text'])<=120 and type(a['data']) is dict and len(canonical(a['data']))<=4096,'GAME_UI_INVALID')
        if 'se' in a:
            from .shared_assets import SE_FILES
            require(a['se'] in SE_FILES,'GAME_UI_INVALID')
    require(len({a['id'] for a in value['actions']})==len(value['actions']),'GAME_UI_INVALID')
    for w in value['widgets']:
        require(type(w) is dict and w.get('type') in ('label','image','state','neeko') and set(w)<={'type','text','path','height','pointer','id'},'GAME_UI_INVALID')
        if w['type']=='label':require(type(w.get('text')) is str and len(w['text'])<=2000,'GAME_UI_INVALID')
        if w['type']=='state':require(type(w.get('pointer')) is str and re.fullmatch(r'(game_state|last_result)(?:/[a-zA-Z0-9_]{1,64}){0,8}',w['pointer']),'GAME_UI_INVALID')
        if w['type']=='image':safe_relative(w.get('path'))
        if w['type']=='neeko':
            from .shared_assets import NEEKO_FILES
            require(type(w.get('id')) is str and 'neeko_'+w['id'] in NEEKO_FILES,'GAME_UI_INVALID')
        require(type(w.get('height',240)) is int and 32<=w.get('height',240)<=600,'GAME_UI_INVALID')
    require(len(canonical(value))<=65536,'GAME_UI_INVALID')
    return value

def safe_relative(name,code=False,*,quiz_media=False,norkanoid_media=False,g08_media=False,g09_media=False):
    require(type(name) is str and 1<=len(name)<=180 and '\\' not in name,'GAME_PACKAGE_PATH')
    p=PurePosixPath(name)
    require(not p.is_absolute() and all(SAFE_NAME.fullmatch(x) and x.upper().split('.')[0] not in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} for x in p.parts) and str(p)==name,'GAME_PACKAGE_PATH')
    passive = ('.json','.png','.jpg','.jpeg','.wav','.webp')
    if g09_media and name=='g09/assets/shrine.mp3':passive+=('.mp3',)
    if g08_media and p.parts[:3]==('g08','assets','music'):passive+=('.mp3',)
    if quiz_media:passive+=('.mp3','.mp4')
    if norkanoid_media:passive+=('.mp3','.flac')
    require(p.suffix.lower() in passive or code and (p.suffix.lower()=='.py' or NATIVE_FILE.fullmatch(name)), 'GAME_PACKAGE_FILE_TYPE')
    return p


def code_digest(files):
    return digest({n:h for n,h in files.items() if n.endswith('.py') or NATIVE_FILE.fullmatch(n)})

def validate_content(root,ui,files):
    """Generic inventory, passive media bounds and executable entry validation."""
    from PySide6.QtGui import QImageReader
    if ui['runtime']==MODULE_RUNTIME:
        require(code_digest(files)==ui['module_hash'],'GAME_MODULE_HASH')
        native_count=sum(bool(NATIVE_FILE.fullmatch(n)) for n in files)
        if native_count:
            require(ui['app_id']=='4' and ui['api'] in (HOST_API, STORY_API) and native_count<=2,'GAME_RUNTIME_UNSUPPORTED')
        module,entry=ui['entrypoint'].split(':')
        require(module.replace('.','/')+'.py' in files,'GAME_ENTRY_MISSING')
        require(1<=sum(n.endswith('.py') for n in files)<=128,'GAME_PACKAGE_SIZE')
    for key,name in ui['assets'].items():
        require(name in files,'GAME_UI_INVALID')
        if Path(name).suffix.lower()=='.wav':
            import wave
            with wave.open(str(root/name),'rb') as sound:
                require(sound.getnchannels() in (1,2) and sound.getsampwidth()==2 and 8000<=sound.getframerate()<=48000 and 0<sound.getnframes()<=sound.getframerate()*90,'GAME_AUDIO_INVALID')
        elif Path(name).suffix.lower() in ('.png','.jpg','.jpeg','.webp'):
            size=QImageReader(str(root/name)).size()
            require(0<size.width()<=4096 and 0<size.height()<=4096 and size.width()*size.height()<=16*1024*1024,'GAME_IMAGE_SIZE')
            require(all(x+w<=size.width() and y+h<=size.height() for x,y,w,h in ui['frames'].get(key,[])),'GAME_UI_INVALID')

class Packages:
    def __init__(self,root,base=None,profile=None,environment=None):
        self.root=Path(root);self.base=Path(base) if base else (app_root()/'production' if environment=='production' else app_root());self.profile=profile;self.environment=environment;owned_directory(self.base)
    def keys(self,fresh=False):return trusted_keys(self.root,self.profile,self.environment,fresh)
    def validate_manifest(self,body):
        require(body['runtime']==RUNTIME,'GAME_RUNTIME_UNSUPPORTED');return body
    def directory(self,aid):return owned_directory(self.base/game_id(aid))
    def state(self,aid):
        path=self.directory(aid)/'state.json'
        state=read_json(path) if path.exists() else {'highest':0,'manifest':None,'active':None}
        require(type(state) is dict and set(state)=={'highest','manifest','active'} and type(state['highest']) is int and 0<=state['highest']<=2**53 and (state['manifest'] is None or type(state['manifest']) is dict) and (state['active'] is None or type(state['active']) is str and re.fullmatch('[0-9a-f]{64}',state['active'])),'GAME_PACKAGE_INVALID')
        return state
    def validate_release(self, body):
        return self.validate_manifest(body)

    def validate_installed(self, body, state):
        return self.validate_manifest(body)

    def installed(self,aid,pinned=None):
        s=self.state(aid)
        active=pinned or s.get('active')
        if not active:return None
        require(type(active) is str and re.fullmatch('[0-9a-f]{64}',active),'GAME_PACKAGE_PATH')
        path=self.directory(aid)/active;require(not path.is_symlink(),'GAME_PACKAGE_PATH')
        manifest=read_json(path/'installed.json');b=manifest['manifest']['body']
        # Recheck the embedded trust key/signature, identity and every file on
        # every launch. Expiration affects online admission, not local recovery.
        checked = checked_manifest(manifest['manifest'], aid, self.keys(), now=min(int(time.time()), b['expires_at']-1), highest=b['serial'])
        require(checked['sha256'] == active, 'GAME_PACKAGE_HASH')
        self.validate_installed(checked, s)
        require(digest(manifest['files'])==b['files_sha256'],'GAME_PACKAGE_HASH')
        for name,sha in manifest['files'].items():
            safe_relative(name,code=b['runtime']==MODULE_RUNTIME,quiz_media=b['app_id']=='6' and b['runtime']==MODULE_RUNTIME, norkanoid_media=b['app_id']=='7' and b['runtime']==MODULE_RUNTIME, g09_media=b['app_id']=='9' and b['runtime']==MODULE_RUNTIME,g08_media=b['app_id']=='8' and b['runtime']==MODULE_RUNTIME);p=path/name
            require(p.resolve().is_relative_to(path.resolve()) and not p.is_symlink() and p.is_file() and p.stat().st_size<=MAX_EXPANDED,'GAME_PACKAGE_PATH')
            require(hashlib.sha256(p.read_bytes()).hexdigest()==sha,'GAME_PACKAGE_HASH')
        ui=ui_document(read_json(path/'game.json'))
        if b.get('contract_hash'):require(ui.get('contract_hash')==b['contract_hash'],'GAME_PACKAGE_MODULE_MISMATCH')
        require(all(ui[k]==b[k] for k in ('app_id','version','module_hash','runtime')),'GAME_PACKAGE_INVALID')
        if b['runtime']==MODULE_RUNTIME:validate_content(path,ui,manifest['files'])
        return {'version':b['version'],'module_hash':b['module_hash'],'path':path,'ui':ui,'hash':b['sha256']}
    def release_manifest(self,aid,cancel):
        return self.fetch_document(BASE_URL + game_id(aid) + '/latest.json', cancel)

    def fetch_document(self, url, cancel):
        require(not cancel(), 'GAME_PACKAGE_CANCELLED')
        with httpx.Client(timeout=httpx.Timeout(15,connect=5),follow_redirects=False,trust_env=False) as http:
            try:
                with http.stream('GET',url) as response:
                    require(response.status_code==200,'GAME_SERVER_OFFLINE',503);raw=bytearray()
                    for data in response.iter_bytes():
                        require(not cancel(),'GAME_PACKAGE_CANCELLED');raw.extend(data);require(len(raw)<=32768,'GAME_MANIFEST_INVALID')
            except httpx.HTTPError:raise CoreError('GAME_SERVER_OFFLINE',503) from None
        return decode(bytes(raw))

    def check(self,aid,cancel=lambda:False):
        keys=self.keys(fresh=True)
        signed=self.release_manifest(aid,cancel)
        with locked(self.directory(aid)):
            s=self.state(aid);b=self.validate_release(checked_manifest(signed,aid,keys,highest=s['highest']))
            old=s.get('manifest')
            require(not old or b['serial']!=old['body']['serial'] or signed==old,'GAME_MANIFEST_CONFLICT')
            require(not old or version_tuple(b['version'])>=version_tuple(old['body']['version']),'GAME_MANIFEST_ROLLBACK')
            s.update(highest=b['serial'],manifest=signed);write_json(self.directory(aid)/'state.json',s)
        return b
    def install(self,aid,signed,cancel=lambda:False,progress=lambda n,total:None,*,repair=False):
        keys=self.keys(fresh=True);directory=self.directory(aid)
        _, max_expanded = package_size_limits(aid)
        with locked(directory):
            s=self.state(aid);b=self.validate_manifest(checked_manifest(signed,aid,keys,highest=s['highest']));token=uuid.uuid4().hex
            target=directory/b['sha256']
            backup=_recover_replacement(target)
            stage=directory/('.stage-'+token);stage.mkdir();archive=stage/'download.zip';content=stage/'content';content.mkdir()
            try:
                require(shutil.disk_usage(directory).free>=b['size']+max_expanded+16*1024*1024,'GAME_DISK_SPACE_LOW')
                sha=hashlib.sha256();n=0
                try:
                    with httpx.Client(timeout=httpx.Timeout(30,connect=5),follow_redirects=False,trust_env=False) as http,http.stream('GET',b['url']) as response,archive.open('xb') as stream:
                        require(response.status_code==200,'GAME_SERVER_OFFLINE',503)
                        for chunk in response.iter_bytes():
                            require(not cancel(),'GAME_PACKAGE_CANCELLED');n+=len(chunk);require(n<=b['size'],'GAME_PACKAGE_SIZE');stream.write(chunk);sha.update(chunk);progress(n,b['size'])
                        stream.flush();os.fsync(stream.fileno())
                except httpx.HTTPError:raise CoreError('GAME_SERVER_OFFLINE',503) from None
                require(n==b['size'] and sha.hexdigest()==b['sha256'],'GAME_PACKAGE_HASH')
                files={};seen=set();total=0
                with zipfile.ZipFile(archive) as z:
                    require(len(z.infolist())<=MAX_FILES,'GAME_PACKAGE_SIZE')
                    for item in z.infolist():
                        require(not cancel(),'GAME_PACKAGE_CANCELLED');name=item.filename
                        require(not item.is_dir() and not item.flag_bits&1 and not stat.S_ISLNK(item.external_attr>>16),'GAME_PACKAGE_PATH');p=safe_relative(name,code=b['runtime']==MODULE_RUNTIME,quiz_media=b['app_id']=='6' and b['runtime']==MODULE_RUNTIME, norkanoid_media=b['app_id']=='7' and b['runtime']==MODULE_RUNTIME, g09_media=b['app_id']=='9' and b['runtime']==MODULE_RUNTIME,g08_media=b['app_id']=='8' and b['runtime']==MODULE_RUNTIME)
                        require(name.casefold() not in seen,'GAME_PACKAGE_PATH');seen.add(name.casefold());total+=item.file_size
                        require(total<=max_expanded and item.file_size<=32*1024*1024 and item.file_size<=max(1024*1024,item.compress_size*200),'GAME_PACKAGE_SIZE')
                        destination=content/str(p);destination.parent.mkdir(parents=True,exist_ok=True);raw=z.read(item);destination.write_bytes(raw);files[name]=hashlib.sha256(raw).hexdigest()
                ui=ui_document(read_json(content/'game.json'));require(all(ui[k]==b[k] for k in ('app_id','version','runtime','module_hash')),'GAME_PACKAGE_INVALID')
                if b.get('contract_hash'):require(ui.get('contract_hash')==b['contract_hash'],'GAME_PACKAGE_MODULE_MISMATCH')
                require(digest(files)==b['files_sha256'],'GAME_PACKAGE_HASH')
                if ui['runtime'] in (LOCAL_RUNTIME,MODULE_RUNTIME):validate_content(content,ui,files)
                for w in ui.get('widgets',[]):
                    if w['type']=='image':
                        require(w['path'] in files and Path(w['path']).suffix.lower() in ('.png','.jpg','.jpeg'),'GAME_UI_INVALID')
                        from PySide6.QtGui import QImageReader
                        size=QImageReader(str(content/w['path'])).size()
                        require(0<size.width()<=4096 and 0<size.height()<=4096 and size.width()*size.height()<=16*1024*1024,'GAME_IMAGE_SIZE')
                marker={'manifest':signed,'files':files}
                write_json(content/'installed.json',marker)
                require(not cancel(),'GAME_PACKAGE_CANCELLED')
                if not target.exists():
                    content.rename(target)
                elif repair:
                    from .game_usage import active
                    require(not active(directory,target.name),'GAME_PACKAGE_IN_USE')
                    target.rename(backup)
                    try:
                        content.rename(target)
                    except OSError:
                        backup.rename(target)
                        raise
                else:
                    require(read_json(target/'installed.json')==marker,'GAME_PACKAGE_CONFLICT')
                # Serialize activation against readers/cleanup. The previous
                # package stays installed until explicit safe garbage collection.
                s.update(active=b['sha256'],highest=b['serial'],manifest=signed);write_json(directory/'state.json',s)
                if backup.exists():
                    with contextlib.suppress(OSError):
                        shutil.rmtree(backup)
                return b
            finally:shutil.rmtree(stage)

PREVIEW_RUNTIMES = {
    '2': {BLANK_RUNTIME, LOCAL_RUNTIME, MODULE_RUNTIME},
    '3': {MODULE_RUNTIME},
    '4': {MODULE_RUNTIME},
    '5': {MODULE_RUNTIME},
    '6': {MODULE_RUNTIME},
    '7': {MODULE_RUNTIME},
    '9': {MODULE_RUNTIME},
    '8': {MODULE_RUNTIME},
}
FIXED_MODULE_HASHES = {BLANK_RUNTIME: BLANK_MODULE_HASH, LOCAL_RUNTIME: LOCAL_MODULE_HASH}


class PreviewKeys(dict):
    def __init__(self, games):
        super().__init__()
        self.scopes = {}
        for app_id, runtimes in games.items():
            require(app_id in PREVIEW_RUNTIMES and type(runtimes) is dict and runtimes
                    and runtimes.keys() <= PREVIEW_RUNTIMES[app_id], 'GAME_PUBLISHER_INVALID')
            for runtime, keys in runtimes.items():
                require(type(keys) is dict and 1 <= len(keys) <= 8, 'GAME_PUBLISHER_INVALID')
                for key_id, public_key in keys.items():
                    require(type(key_id) is str and key_id not in self and re.fullmatch('[A-Za-z0-9_-]{1,48}', key_id)
                            and type(public_key) is str and re.fullmatch('[0-9a-f]{64}', public_key),
                            'GAME_PUBLISHER_INVALID')
                    self[key_id] = public_key
                    self.scopes[key_id] = (app_id, runtime)

    def allows(self, key_id, body):
        app_id, runtime = body['app_id'], body['runtime']
        if self.scopes.get(key_id) != (app_id, runtime):
            return False
        expected_hash = FIXED_MODULE_HASHES.get(runtime)
        return ((expected_hash is None or expected_hash == body['module_hash'])
                and (app_id not in ('3','4','5','6','7','8','9') or 'contract_hash' not in body))


class PreviewPackages(Packages):
    """Per-game publisher trust and approved production releases."""
    def release_manifest(self, aid, cancel):
        if self.environment != 'production':
            return super().release_manifest(aid, cancel)
        gid = game_id(aid)
        catalogue = self.fetch_document(BASE_URL + 'mainnet-releases.json', cancel)
        require(isinstance(catalogue, dict), 'GAME_MANIFEST_INVALID')
        require(aid in catalogue, 'GAME_PREVIEW_SCOPE')
        version = catalogue[aid]
        require(isinstance(version, str) and re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', version),
                'GAME_PACKAGE_VERSION')
        signed = self.fetch_document(f'{BASE_URL}{gid}/{version}.json', cancel)
        body = signed.get('body') if isinstance(signed, dict) else None
        require(isinstance(body, dict) and (body.get('app_id'), body.get('version')) == (aid, version),
                'GAME_PREVIEW_SCOPE')
        return signed

    def install(self, aid, signed, cancel=lambda:False, progress=lambda n,total:None, *, repair=False):
        if self.environment == 'production':
            require(self.release_manifest(aid, cancel) == signed, 'GAME_PREVIEW_SCOPE')
        return super().install(aid, signed, cancel, progress, repair=repair)

    def directory(self,aid):
        require(aid in PREVIEW_RUNTIMES and self.environment in ('test','production'),'GAME_PREVIEW_SCOPE')
        return super().directory(aid)

    def keys(self,fresh=False):
        require(self.environment in ('test','production'),'GAME_PREVIEW_SCOPE')
        assets = self.root / 'assets/games'
        games = {}
        for app_id in PREVIEW_RUNTIMES:
            path = assets / f'g{int(app_id):02d}_publisher_key.json'
            if app_id in ('4','5','6','7','8','9') and not path.exists():
                continue
            spec = read_json(path)
            require(type(spec) is dict and set(spec) == {'app_id', 'runtimes'}
                    and spec['app_id'] == app_id, 'GAME_PUBLISHER_INVALID')
            games[app_id] = spec['runtimes']
        return PreviewKeys(games)

    def validate_manifest(self, body):
        # Install only the signed release admitted by check() for this environment.
        if self.environment == 'production':
            approved = self.state(body['app_id'])['manifest']
            require(approved and approved['body'] == body, 'GAME_PREVIEW_SCOPE')
        return self.validate_release(body)

    def validate_installed(self, body, state):
        # The active hash was recorded by install() after production approval.
        # An older installation can still be pinned by an unsettled game.
        if self.environment == 'production' and body['sha256'] != state['active']:
            pins = (model.BASE / 'production' / 'games' / body['app_id']).glob('*/package.json')
            require(any(read_json(pin).get('hash') == body['sha256'] for pin in pins), 'GAME_PREVIEW_SCOPE')
        return self.validate_release(body)

    def validate_release(self, body):
        if body['app_id']=='9':
            require(self.environment in ('test','production') and body['runtime']==MODULE_RUNTIME and 'contract_hash' not in body,'GAME_PREVIEW_SCOPE')
            require((version_tuple(body['min_client']),body.get('min_client_build',0))>=((0,8,9),2),'CLIENT_UPDATE_REQUIRED')
            return body
        if body['app_id']=='8':
            minimum = version_tuple(body['min_client'])
            require(self.environment in ('test','production') and body['runtime']==MODULE_RUNTIME
                    and 'contract_hash' not in body,'GAME_PREVIEW_SCOPE')
            require(minimum >= (0,8,8) and (minimum > (0,8,8) or body.get('min_client_build',0) >= 8),
                    'CLIENT_UPDATE_REQUIRED')
            return body
        if body['app_id']=='7':
            minimum = version_tuple(body['min_client'])
            require(self.environment in ('test','production') and body['runtime']==MODULE_RUNTIME
                    and 'contract_hash' not in body,'GAME_PREVIEW_SCOPE')
            require(minimum >= (0,8,8) and (minimum > (0,8,8) or body.get('min_client_build',0)>=3),
                    'CLIENT_UPDATE_REQUIRED')
            return body
        if body['app_id']=='6':
            require(self.environment in ('test','production') and body['runtime']==MODULE_RUNTIME and 'contract_hash' not in body,
                    'GAME_PREVIEW_SCOPE')
            minimum=version_tuple(body['min_client'])
            require(minimum>=(0,8,7) and (minimum>(0,8,7) or body.get('min_client_build',0)>=14),
                    'CLIENT_UPDATE_REQUIRED')
            return body
        if body['app_id']=='5':
            require(self.environment in ('test','production') and body['runtime']==MODULE_RUNTIME and 'contract_hash' not in body,
                    'GAME_PREVIEW_SCOPE')
            minimum=version_tuple(body['min_client'])
            required_build=12 if version_tuple(body['version'])>=(0,2,4) else 10
            require(minimum>=version_tuple('0.8.6') and
                    (minimum>version_tuple('0.8.6') or body.get('min_client_build',0)>=required_build), 'CLIENT_UPDATE_REQUIRED')
            return body
        if body['app_id']=='4':
            require(self.environment in ('test','production') and body['runtime']==MODULE_RUNTIME and 'contract_hash' not in body,
                    'GAME_PREVIEW_SCOPE')
            require(version_tuple(body['min_client'])>=version_tuple('0.8.5'),'CLIENT_UPDATE_REQUIRED')
            return body
        if body['app_id']=='3':
            require(self.environment in ('test','production') and body['runtime']==MODULE_RUNTIME and 'contract_hash' not in body,
                    'GAME_PREVIEW_SCOPE')
            require(version_tuple(body['min_client'])>=version_tuple('0.8.4')
                    and (version_tuple(body['min_client'])>version_tuple('0.8.4') or body.get('min_client_build',0)>=3),
                    'CLIENT_UPDATE_REQUIRED')
            return body
        require(self.environment in ('test','production') and body['app_id']=='2' and ((body['runtime'],body['module_hash']) in ((BLANK_RUNTIME,BLANK_MODULE_HASH),(LOCAL_RUNTIME,LOCAL_MODULE_HASH)) or body['runtime']==MODULE_RUNTIME),'GAME_PREVIEW_SCOPE')
        require(version_tuple(body['min_client'])>=version_tuple('0.8.3'),'CLIENT_UPDATE_REQUIRED')
        return body

def _recover_replacement(target):
    # An interrupted same-hash repair can leave the old directory here.
    # If both exist, the staged and fully verified replacement was published.
    backup=target.with_name('.repair-'+target.name)
    require(not target.is_symlink() and not backup.is_symlink(),'GAME_PACKAGE_PATH')
    if backup.exists():
        require(backup.is_dir(),'GAME_PACKAGE_PATH')
        if target.exists():
            require(target.is_dir(),'GAME_PACKAGE_PATH')
            shutil.rmtree(backup)
        else:
            backup.rename(target)
    require(not target.exists() or target.is_dir(),'GAME_PACKAGE_PATH')
    return backup


def cleanup(base=None):
    if base is None and (app_root()/'production').is_dir():
        cleanup(app_root()/'production')
    base=Path(base) if base else app_root()
    try:owned_directory(base)
    except (OSError,CoreError):return
    for game in base.iterdir():
        if game.is_symlink() or not game.is_dir() or not re.fullmatch('g[0-9]{2,6}',game.name):continue
        try:_cleanup_game(game)
        except (OSError,ValueError,TypeError,KeyError,CoreError):
            # An invalid cache is not permission to delete it, and must not
            # prevent the wallet or another installed game from opening.
            from .diagnosis import event
            event('game_package_cleanup_deferred',game_id=game.name)

def _cleanup_game(game):
        with locked(game):
            for backup in game.glob('.repair-*'):
                if re.fullmatch(r'\.repair-[0-9a-f]{64}',backup.name):
                    _recover_replacement(game/backup.name.removeprefix('.repair-'))
            state_path=game/'state.json'
            if not state_path.exists():return
            state=read_json(state_path) if state_path.exists() else {}
            require(type(state) is dict and set(state)=={'highest','manifest','active'} and (state.get('active') is None or type(state['active']) is str and re.fullmatch('[0-9a-f]{64}',state['active'])),'GAME_PACKAGE_INVALID')
            keep={state.get('active')}
            from .game_usage import active as package_in_use
            for marker in game.glob('.use-*.lock'):
                match=re.fullmatch(r'\.use-([0-9a-f]{64})-[0-9a-f]{32}\.lock',marker.name)
                if match and package_in_use(game,match[1]):keep.add(match[1])
            # Pending/recovery pins live beside signed requests, outside app/.
            aid=str(int(game.name[1:]))
            for environment in ('test','production'):
                journal_dir=model.BASE/environment/'games'/aid
                if journal_dir.is_dir():
                    for pin in journal_dir.glob('*/package.json'):
                        try:keep.add(read_json(pin)['hash'])
                        except (OSError,KeyError,CoreError):
                            # Unknown pins prevent collecting installed data.
                            keep.update(p.name for p in game.iterdir() if p.is_dir())
            for path in game.iterdir():
                if path.is_symlink():continue
                if path.is_dir() and re.fullmatch(r'\.stage-[0-9a-f]{32}',path.name):shutil.rmtree(path)
                elif path.is_dir() and re.fullmatch('[0-9a-f]{64}',path.name) and path.name not in keep:
                    # A package marker proves this is our immutable data, never
                    # a user-selected folder or game save directory.
                    if (path/'installed.json').is_file():
                        from .game_usage import active
                        if not active(game,path.name):shutil.rmtree(path)
