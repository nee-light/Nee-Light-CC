import hashlib
import base64
import os
import re
import json
import secrets
import shutil
import time
from pathlib import Path
from urllib.parse import urlparse
from nee_core.protocol import CoreError,atomic_write,load_key,public_hex,account_id,decode,write_json,require,identifier
from nee_core.wallet import WALLET_SCHEME,DERIVATION_PATH,key_from_entropy,recovery_words,recovery_entropy
from nee_core.address import ADDRESS_SCHEME
from . import VERSION,CORE_RELEASE,CLIENT_API_VERSION
from .endpoints import CORE_URLS
from . import windows_crypto
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

BASE=Path.home()/"nee-light-data/client-v03"
TEST_PROFILE=None

def defaults():
    return {"sound":{"enabled":False,"volume":50},"language_selected":False,"drawer_names":{},"selected":"test" if TEST_PROFILE else "production","language":"ja","active_tab":"nee","external":{
        "polygon":{"address":"","rpc":"https://polygon-bor-rpc.publicnode.com"},
        "solana":{"address":"","rpc":"https://api.mainnet-beta.solana.com"}},"networks":{
        "production":{"url":CORE_URLS['production'],"chain_id":"","core_public_key":"","genesis_hash":"","name":"マイドロワー","card_style":"auto"},
        "test":{"url":CORE_URLS['test'],"chain_id":"","core_public_key":"","genesis_hash":"","name":"テスト用ドロワー","card_style":"auto"}}}

def external_metadata(profile,chain="solana"):
    # Public metadata only; never persist arbitrary imported fields/secrets.
    values=profile.get('accounts',[])
    if not isinstance(values,list) or len(values) not in (0,1,5) or not all(type(a) is str and re.fullmatch('0x[0-9a-fA-F]{40}' if chain=='polygon' else '[1-9A-HJ-NP-Za-km-z]{32,44}',a) for a in values) or len(set(a.lower() if chain=='polygon' else a for a in values))!=len(values):values=[]
    selected=profile.get('selected_account',0)
    if type(selected) is not int or not 0<=selected<max(1,len(values)):selected=0
    key=profile.get('key_id','')
    if not isinstance(key,str) or not re.fullmatch('[0-9a-f]{64}',key):key=''
    return {'accounts':list(values),'selected_account':selected,'key_id':key}

def load_settings():
    value=defaults()
    try:
        saved=decode((BASE/"settings.json").read_bytes())
        value["drawer_names"]=valid_names(saved.get("drawer_names",{}))
        audio=saved.get("sound",{})
        if type(audio) is dict:value["sound"]=sound_settings(audio)
        value["language_selected"]=(saved.get("language_selected", True) is True
                                    and saved.get("language") in ("ja","en","es","ko","zh","ru"))
        if saved.get("selected") in value["networks"]: value["selected"]=saved["selected"]
        for key in ("language","active_tab"):
            if isinstance(saved.get(key),str):value[key]=saved[key]
        for chain in value["external"]:
            for key in value["external"][chain]:
                if isinstance(saved.get("external",{}).get(chain,{}).get(key),str):value["external"][chain][key]=saved["external"][chain][key]
        for chain in value["external"]:value["external"][chain].update(external_metadata(saved.get("external",{}).get(chain,{}),chain))
        if value["external"]["polygon"]["rpc"].rstrip("/") in ("https://polygon-rpc.com","https://polygon.drpc.org"):value["external"]["polygon"]["rpc"]=defaults()["external"]["polygon"]["rpc"]
        for env in value["networks"]:
            for key in value["networks"][env]:
                if isinstance(saved.get("networks",{}).get(env,{}).get(key),str): value["networks"][env][key]=saved["networks"][env][key]
    except (OSError,CoreError,AttributeError): pass
    if value["language"] not in ("ja","en","es","ko","zh","ru"):value["language"]="ja"
    if TEST_PROFILE:value["selected"]="test"
    return value

def valid_names(value):
    if not isinstance(value,dict):return {}
    return {k:v for k,v in list(value.items())[-256:] if isinstance(k,str) and len(k)<150 and isinstance(v,str) and 0<len(v.strip())<=60}

def drawer_name(name):
    name=str(name or '').strip()
    require(0<len(name)<=60 and name not in ('読み込んだドロワー',),'DRAWER_NAME_REQUIRED')
    return name

def save_settings(value):
    safe=defaults();safe["language_selected"]=value.get("language_selected",True) is True;safe["drawer_names"]=valid_names(value.get("drawer_names",{})); safe["selected"]=value["selected"]
    require(safe["selected"] in safe["networks"],"WRONG_CHAIN")
    for env in safe["networks"]:
        for key in safe["networks"][env]: safe["networks"][env][key]=str(value["networks"][env].get(key,""))
    safe["language"]=value.get("language","ja") if value.get("language") in ("ja","en","es","ko","zh","ru") else "ja"
    safe["active_tab"]=value.get("active_tab","nee") if value.get("active_tab") in ("polygon","solana","nee") else "nee"
    for chain in safe["external"]:
        for key in safe["external"][chain]:safe["external"][chain][key]=str(value.get("external",{}).get(chain,{}).get(key,safe["external"][chain][key]))
    for chain in safe["external"]:safe["external"][chain].update(external_metadata(value.get("external",{}).get(chain,{}),chain))
    audio=value.get("sound",{})
    safe["sound"]=sound_settings(audio)
    write_json(BASE/"settings.json",safe)

def sound_settings(audio):
    volume=max(0,min(100,audio.get('volume',50))) if type(audio.get('volume',50)) is int else 50
    last=audio.get('last_volume',volume or 50)
    return {'enabled':audio.get('enabled') is True,'volume':volume,'last_volume':max(1,min(100,last)) if type(last) is int else 50}

def validate_url(url,environment):
    require(not any(c in url for c in '\r\n\t'),"URL_INVALID")
    try:
        parsed=urlparse(url)
        require(parsed.port is None or 1<=parsed.port<=65535,"URL_INVALID")
    except ValueError:raise CoreError("URL_INVALID") from None
    require(parsed.hostname and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment,"URL_INVALID")
    prefix='/test' if environment=='test' else '/main'
    require(parsed.path in ('','/',prefix,prefix+'/'),"URL_INVALID")
    require(parsed.scheme=="https" or (environment=="test" and parsed.scheme=="http" and parsed.hostname in ("127.0.0.1","localhost","::1")),"HTTPS_REQUIRED")
    return url.rstrip("/")

def check_info(info,environment,profile):
    require(info.get("environment")==environment,"WRONG_CHAIN")
    # Future product versions may explicitly retain this command contract.
    # An unchanged API number alone does not authorize new money semantics.
    compat=info.get('compatibility',{})
    compatible=type(compat) is dict and compat.get('consensus')==4 and compat.get('core_api')==17 and type(compat.get('command_releases')) is list and all(type(x) is str for x in compat['command_releases']) and CORE_RELEASE in compat['command_releases']
    require(info.get("release")==CORE_RELEASE or compatible,"VERSION_MISMATCH")
    require(info.get("required_client_version") in (CLIENT_API_VERSION,VERSION),"CLIENT_UPDATE_REQUIRED")
    require(info.get('wallet_scheme')==WALLET_SCHEME and info.get('address_scheme')==ADDRESS_SCHEME
            and info.get('derivation_path')==DERIVATION_PATH and info.get('recovery_words')==24
            and info.get('recovery_language')=='english',"WALLET_SCHEME_MISMATCH")
    identifier(info.get("chain_id"))
    for key in ("core_public_key","genesis_hash"):
        require(isinstance(info.get(key),str) and len(info[key])==64 and all(c in '0123456789abcdef' for c in info[key]),"INVALID_CORE_INFO")
    for key in ("chain_id","core_public_key","genesis_hash"):
        require(isinstance(info.get(key),str) and info[key],"INVALID_CORE_INFO")
        require(not profile.get(key) or profile[key]==info[key],"WRONG_CHAIN")
    return info

def wallet_path(environment):
    require(environment in ("test","production"),"WRONG_CHAIN")
    return BASE/environment/"wallet.dpapi"

class Wallet:
    def __init__(self,environment,entropy,backed_up=False):
        require(environment in ('test','production'),'WRONG_CHAIN')
        require(type(entropy) is bytes and len(entropy)==32,'INVALID_RECOVERY_ENTROPY')
        self.environment,self.entropy,self.backed_up=environment,entropy,backed_up;self.name=""
        self.key=key_from_entropy(entropy)
        self.public_key=public_hex(self.key); self.account=account_id(self.public_key)

    def save(self):
        raw=json.dumps({"format":2,"scheme":WALLET_SCHEME,"derivation_path":DERIVATION_PATH,
            "environment":self.environment,"entropy":self.entropy.hex(),"backed_up":self.backed_up,"name":self.name}).encode()
        atomic_write(wallet_path(self.environment),b"NEE-WALLET-2\0"+windows_crypto.protect(raw))

    @classmethod
    def load(cls,environment):
        path=wallet_path(environment)
        require(path.stat().st_size<=16384,'WALLET_INVALID')
        raw=path.read_bytes()
        require(raw.startswith(b"NEE-WALLET-2\0"),"WALLET_FORMAT_UNSUPPORTED")
        value=decode(windows_crypto.unprotect(raw[13:]))
        require(value.get('format')==2 and value.get('scheme')==WALLET_SCHEME
                and value.get('derivation_path')==DERIVATION_PATH,'WALLET_FORMAT_UNSUPPORTED')
        require(value.get("environment")==environment,"WRONG_CHAIN")
        require(isinstance(value.get('entropy'),str) and re.fullmatch('[0-9a-f]{64}',value['entropy']),'WALLET_INVALID')
        wallet=cls(environment,bytes.fromhex(value['entropy']),value.get("backed_up") is True)
        wallet.name=str(value.get("name", ""))[:60]
        return wallet

    @classmethod
    def create(cls,environment):
        require(not wallet_path(environment).exists(),"WALLET_EXISTS")
        wallet=cls(environment,secrets.token_bytes(32)); wallet.save(); return wallet

    def seed(self):
        return recovery_words(self.entropy)

    @classmethod
    def restore(cls,environment,seed):
        wallet=wallet_from_seed(environment,seed)
        if wallet_path(environment).exists():
            path=wallet_path(environment)
            shutil.copy2(path,path.with_name("wallet.previous-"+secrets.token_hex(4)+".dpapi"))
        wallet.save()
        # Old registration requests belong to the previous key, never replay them for a restored key.
        (BASE/environment/"registration.json").unlink(missing_ok=True)
        return wallet

MESSAGES={
    "WRONG_CHAIN":"保存済みのネットワーク情報と接続先が一致しないため、接続を中止しました。ネットワークを確認してください。",
    "URL_INVALID":"自動取得した接続情報を確認できません。管理者へ確認してください。",
    "HTTPS_REQUIRED":"メインや外部接続にはHTTPSのURLが必要です。",
    "VERSION_MISMATCH":"対応するCoreの共通リリースが異なります。",
    "CLIENT_UPDATE_REQUIRED":"このClientの更新が必要です。",
    "AUTH_REQUIRED":"認証の有効期限が切れました。再接続してください。",
    "AUTH_CHALLENGE_EXPIRED":"本人確認の有効期限が切れました。接続・更新をやり直してください。",
    "CREDENTIAL_SAVE_FAILED":"鍵を暗号化保存できません。保存先・権限・Windowsユーザーを確認してください。",
    "WINDOWS_CREDENTIAL_STORE_REQUIRED":"ウォレットの作成・復元はWindows版で実行してください。",
    "NODE_WAITING":"Coreが検証・保存ノードを待っています。しばらくして更新してください。",
    "CORE_UPDATING":"現在Coreをバージョンアップ中です。",
    "CORE_TEST_FAILED":"Coreの起動検査で停止しています。管理者へ追跡IDを伝えてください。",
    "AUTH_RATE_LIMIT":"認証要求が多いため、少し待って再接続してください。",
    "NETWORK_ERROR":"Coreに接続できません。通信・Coreの稼働を確認してください。",
    "CLIENT_API_REQUIRED":"CoreにClient APIの追加が必要です。管理者へ連絡してください。",
    "WALLET_EXISTS":"このネットワークのウォレットは既にあります。",
    "WALLET_MISSING":"ウォレットを作成またはシードから復元してください。",
    "SETTINGS_ERROR":"設定を保存できません。保存先の空き容量と権限を確認してください。",
    "CORE_TRUST_CANCELLED":"接続先の照合をキャンセルしました。",
    "REGISTRATION_CONTEXT_MISMATCH":"保存済みの登録要求と接続先が異なります。管理者へ確認してください。",
    "INVALID_RECOVERY_SEED":"復元用シードの形式または確認値が一致しません。",
    "WALLET_LOCKED":"ウォレットを復号できません。元のWindowsユーザーか復元用シードを確認してください。",
    "BACKUP_REQUIRED":"復元用シードを紙に控え、バックアップ確認を完了してください。",
    "PERMISSION_DENIED":"このアカウントには操作権限がありません。",
}

MESSAGES.update({
    'TRANSFER_PENDING':'前の送信の結果を確認してください。新しい送信はまだ作りません。',
    'TRANSFER_CONTEXT_MISMATCH':'保存済み送信と現在のドロワー／チェーンが異なります。元の環境で確認してください。',
    'TRANSFER_REVIEW_CHANGED':'残高・手数料・nonceまたは確認の有効時間が変わりました。入力から再確認してください。',
    'BANK_DIRECT_PAYMENT_DISABLED':'この送信先には通常送信できません。利用者の受取アドレスを確認してください。',
    'TEST_PROFILE_INVALID':'テスト名は英小文字から始まる32文字以内の英小文字・数字・_・-にしてください。',
    'TEST_PROFILE_ONLY':'この起動は送受信確認用です。テストネットを使用してください。',
    'SELF_TRANSFER':'自分自身のアドレスには送信できません。',
    'INVALID_AMOUNT':'金額は正の数字で入力してください。このチェーンの小数桁数を超える入力はできません。',
    'INSUFFICIENT_BALANCE':'送信額と手数料の合計に対して、利用可能なNEECOが不足しています。',
    'ACCOUNT_NOT_FOUND':'送信先のドロワーがこのネットワークに登録されていません。',
    'ALIAS_NOT_FOUND':'このネットワークにそのエイリアスはありません。',
    'PUBLIC_ADDRESS_INVALID':'2xアドレスまたは登録済みのエイリアスを確認してください。',
    'PAIR_DAILY_LIMIT':'同じ相手への1日100,000 NEECOの上限を超えています。',
    'PAIR_DAILY_LIMIT_EXCEEDED':'同じ相手への本日の送信上限を超えています。',
    'REGISTRATION_EXPIRED':'保存済みの登録要求が期限切れです。処理IDを添えて確認してください。',
})

MESSAGES.update({
    'RECOVERY_PAIR_INVALID':'バックアップと復元用Keyの組み合わせが正しくありません。',
    'RECOVERY_SEPARATE':'復元用Keyはバックアップと別のフォルダーに保存してください。',
    'RECOVERY_DIFFERENT':'現在のウォレットと全アドレスが一致する鍵が必要です。設定は変更していません。',
    'RECOVERY_CHANGED':'対象が変更されました。鍵の管理を開き直してください。',
    'RECOVERY_BUSY':'送金・購入などの処理が完了してから、もう一度お試しください。',
    'RECOVERY_PASSWORD':'退避した鍵を開けません。同じWindowsユーザーと退避時のパスワードが必要です。',
    'RECOVERY_STORAGE':'ファイルの読込・保存に失敗しました。保存先とアクセス権を確認してください。',
})
def message(code): return MESSAGES.get(code,"処理を完了できません。エラーコードと追跡IDを管理者へ伝えてください。")


def format_amount(value,decimals=0,minimum=0):
    require(type(decimals) is int and 0<=decimals<=36,"INVALID_AMOUNT")
    require(type(value) is int or (isinstance(value,str) and bool(re.fullmatch(r"[0-9]{1,100}",value))),"INVALID_AMOUNT")
    n=int(value);require(n>=0,"INVALID_AMOUNT")
    scale=10**decimals
    text=str(n//scale)+(f".{n%scale:0{decimals}d}" if decimals else "")
    if minimum>decimals:text+=("." if not decimals else "")+"0"*(minimum-decimals)
    return text

TONES=(("blue",0),("green",100),("orange",1000),("silver",10000),("gold",21000),("rose",210000),("red",2100000),("black",21000000))

def backup_key(password,salt):
    return Scrypt(salt=salt,length=32,n=32768,r=8,p=1).derive(password.encode())

def backup_encrypt(wallet,password,name=None):
    require(isinstance(password,str) and 4<=len(password)<=1024,"BACKUP_PASSWORD_REQUIRED")
    salt=os.urandom(16);nonce=os.urandom(12)
    metadata={"format":"NEE-CLIENT-BACKUP-3","scheme":WALLET_SCHEME,"derivation_path":DERIVATION_PATH,
              "environment":wallet.environment,"public_key":wallet.public_key,"account_id":wallet.account}
    aad=json.dumps(metadata,sort_keys=True,separators=(",",":")).encode()
    key=backup_key(password,salt)
    cipher=AESGCM(key).encrypt(nonce,json.dumps({"seed":wallet.seed(),"name":str(name if name is not None else wallet.name)[:60]},ensure_ascii=False).encode(),aad)
    return {**metadata,"salt":salt.hex(),"nonce":nonce.hex(),"ciphertext":base64.b64encode(cipher).decode()}

def backup_decrypt(raw,password,environment):
    require(len(raw)<=16384,"BACKUP_INVALID")
    require(isinstance(password,str) and 4<=len(password)<=1024,'BACKUP_PASSWORD_REQUIRED')
    return _decrypt_backup(raw,environment,lambda salt:backup_key(password,salt))

def _decrypt_backup(raw,environment,derive_key):
    require(len(raw)<=16384,"BACKUP_INVALID")
    try:
        value=json.loads(raw)
        metadata={k:value[k] for k in ("format","scheme","derivation_path","environment","public_key","account_id")}
        require(metadata["format"] in ("NEE-CLIENT-BACKUP-2","NEE-CLIENT-BACKUP-3") and metadata['scheme']==WALLET_SCHEME
                and metadata['derivation_path']==DERIVATION_PATH,"BACKUP_INVALID")
        require(metadata["environment"]==environment,"WRONG_CHAIN")
        salt=bytes.fromhex(value["salt"]);nonce=bytes.fromhex(value["nonce"])
        require(len(salt)==16 and len(nonce)==12,"BACKUP_INVALID")
        key=derive_key(salt)
        aad=json.dumps(metadata,sort_keys=True,separators=(",",":")).encode()
        seed=AESGCM(key).decrypt(nonce,base64.b64decode(value["ciphertext"],validate=True),aad).decode()
        name=''
        if metadata['format']=='NEE-CLIENT-BACKUP-3':
            payload=json.loads(seed);seed=payload['seed'];name=payload.get('name','')
            require(isinstance(name,str) and len(name)<=60,'BACKUP_INVALID')
        wallet=wallet_from_seed(environment,seed);wallet.name=name
        require(wallet.public_key==value["public_key"] and wallet.account==value["account_id"],"BACKUP_INVALID")
        return wallet
    except CoreError:raise
    except Exception:raise CoreError("BACKUP_INVALID") from None

def wallet_from_seed(environment,seed):
    return Wallet(environment,recovery_entropy(seed),True)

MESSAGES.update({
    "BACKUP_INVALID":"バックアップの形式・パスワード・対象ネットワークを確認してください。",
    "BACKUP_PASSWORD_REQUIRED":"バックアップ用のパスワードを4文字以上（推奨8文字以上）で設定してください。",
    "BACKUP_REQUIRED_FOR_REPLACE":"現在のドロワーのバックアップを保存・確認してから進めてください。",
    "UNAVAILABLE":"この機能は現在のCoreでは利用できません。",
    "PUBLIC_ADDRESS_INVALID":"公開アドレスの形式を確認してください。",
    "EXTERNAL_RPC_FAILED":"外部チェーンの所持数を取得できません。前回の値は最終取得結果です。",
    "CLIENT_BUSY":"処理の完了を待ってから操作してください。",
    "CLIPBOARD_FAILED":"コピーできませんでした。表示文字を選択して手動でコピーしてください。",
})

MESSAGES.update({"LOCAL_STORAGE_FAILED":"端末へ保存できません。空き容量・保存先・権限を確認してください。",
    "BLOCK_NOT_FOUND":"指定した高さのブロックを取得できません。高さと取得元を確認してください。",
    "ALREADY_EXISTS":"同じ名前のファイルが存在します。別の保存先を選択してください。"})

MESSAGES.update({
    'RECOVERY_WORD_COUNT':'シードは英語24単語です。順番と単語数を確認してください。',
    'INVALID_RECOVERY_SEED':'シードの単語・順番・チェックサムを確認してください。',
    'WALLET_FORMAT_UNSUPPORTED':'旧形式のドロワーは使えません。Core 0.3対応の24単語で作成・復元してください。',
    'WALLET_SCHEME_MISMATCH':'Coreのアドレス・シード方式が対応仕様と一致しません。管理者へ確認してください。',
    'REQUEST_RATE_LIMIT':'要求数が制限されています。表示された待ち時間後に再試行します。',
    'HTTP_CAPACITY':'Coreの同時受付が混み合っています。待機後に再試行します。',
    'RETRY_WAIT':'通信の再試行を待っています。',
    'RETRY_EXHAUSTED':'自動再試行を終了しました。通信とCoreの状態を確認し、接続・更新してください。',
})

MESSAGES.update({
 'DISCOVERY_NOT_DEPLOYED':'接続サービスを確認できません。接続先とネットワークをご確認ください。',
 'DISCOVERY_UNAVAILABLE':'接続サービスにアクセスできません。インターネット接続を確認し、しばらくしてから再試行してください。',
 'DISCOVERY_UNTRUSTED':'接続情報の配布元を確認できません。管理者へ確認してください。',
 'DISCOVERY_INVALID':'接続情報の形式または署名を確認できません。',
 'DISCOVERY_EXPIRED':'接続情報の有効期限が切れています。配布情報の更新をお待ちください。',
 'DISCOVERY_ROLLBACK':'以前より古い接続情報を受け取ったため、接続を中止しました。',
 'DISCOVERY_AMBIGUOUS':'接続先を一意に確認できません。時間をおいて再試行してください。解消しない場合はサポートへご連絡ください。',
 'DISCOVERY_CANCELLED':'接続先の取得を中止しました。',
 'GAME_WINDOW_EXPIRED':'ゲームの接続確認が失効しました。ウィンドウを閉じて開き直してください。',
})

MESSAGES["DRAWER_NAME_REQUIRED"]="ドロワー名を入力してください。"

MESSAGES['TRANSFER_VERSION_CHANGED']='旧版で作成した送信です。結果の確認を続けてください。未受付の場合は期限切れと未使用を確認してから新しい送信を作成します。'

MESSAGES.update({
 'PASSWORD_TOO_SHORT':'パスワードを8文字以上で入力してください。',
 'PASSWORD_MISMATCH':'2つのパスワードが一致しません。',
 'PASSWORD_OR_VAULT_INVALID':'パスワードが違うか、ファイルを正しく読み込めません。',
 'BACKUP_CONFIRMATION_REQUIRED':'シードまたは元の秘密鍵を控えたことを確認してください。',
 'RECOVERY_CONFIRMATION_FAILED':'指定された番号の単語が一致しません。控えを確認してください。',
 'SOLANA_WALLET_EXISTS':'保存済みのSolana鍵があります。設定から管理してください。',
 'SOLANA_ACCOUNT_INVALID':'このアドレス番号を使うには、設定から一度ロック解除してください。',
 'SOLANA_KEY_INVALID':'Solana秘密鍵の形式を確認してください。64バイトのBase58またはJSON配列に対応しています。',
 'SOLANA_VAULT_INVALID':'Solanaの暗号化ファイルを正しく読み込めません。',
 'FILE_EXISTS':'同名のファイルがあります。別の名前を選んでください。',
})

MESSAGES['EXTERNAL_RPC_INVALID_JSON']='接続先RPCの応答形式を正しく読み取れませんでした。'

MESSAGES.update({
 'POLYGON_WALLET_EXISTS':'保存済みのPolygon鍵があります。設定から管理してください。',
 'POLYGON_ACCOUNT_INVALID':'このアドレス番号は利用できません。設定から鍵を確認してください。',
 'POLYGON_KEY_INVALID':'Polygon秘密鍵は32バイト・64桁の16進数で入力してください。0x付きも使えます。',
 'POLYGON_VAULT_INVALID':'Polygonの暗号化ファイルを正しく読み込めません。',
 'POLYGON_OPERATION_FAILED':'Polygonの鍵操作を完了できませんでした。',
})


MESSAGES['EXTERNAL_PROTOCOL_CHANGED']='接続先ネットワークのデータ形式を安全に確認できません。Clientの更新またはRPC設定を確認してください。'
MESSAGES['EXTERNAL_RPC_UNSUPPORTED']='接続先RPCが必要な機能に対応していません。RPC設定を確認してください。'

MESSAGES.update({
 'SEARCH_INVALID':'検索条件を確認してください。アドレス・ハッシュ・処理IDは完全な値を入力します。',
 'SEARCH_CACHE_LIMIT':'検索結果が一時保存の上限に達しました。日付の範囲を狭くして検索してください。',
 'ADDRESS_CHECKSUM_INVALID':'宛先アドレスの大文字・小文字の組み合わせが一致しません。コピー元を確認してください。',
 'RECIPIENT_UNSUPPORTED':'この宛先の種類では安全な受取を確認できません。通常のウォレットアドレスを確認してください。',
 'EXTERNAL_FEE_INSUFFICIENT':'ネットワーク手数料用のPOLまたはSOLが不足しています。残高をご確認ください。',
 'EXTERNAL_PREFLIGHT_FAILED':'ネットワーク上の事前検証に失敗しました。残高・宛先・ネットワークの状態を確認してください。',
 'EXTERNAL_TRANSFER_PENDING':'未確定の送信があります。新たに送信せず、先の処理の状態を確認してください。',
 'EXTERNAL_BLOCKHASH_EXPIRED':'送信確認の有効期間が過ぎました。再度、送信内容と費用を確認してください。',
 'EXTERNAL_JOURNAL_INVALID':'保存した署名済み処理を検証できません。送信を停止しています。',
 'EXTERNAL_CONTEXT_MISMATCH':'鍵・アドレス・ネットワークの組み合わせが変わりました。設定を確認してください。',
 'EXTERNAL_RECEIPT_INVALID':'送信結果の識別情報を確認できません。保存済みの取引IDから状態を確認してください。',
 'ALIAS_EXISTS':'そのエイリアスはすでに使用されています。別の名前を入力してください。',
 'ALIAS_INVALID':'エイリアスの文字数と使用できる文字を確認してください。',
 'CLIENT_BUSY':'ほかの確認処理が終わるまでお待ちください。',
})

MESSAGES.update({'ECONOMY_UPGRADE_REQUIRED':'CoreのNEECO手数料・小数点精度の有効化が必要です。管理者がNEECO手数料・精度の移行を完了してから再度確認してください。',
'ALIAS_INVALID':'名前は5〜32文字です。先頭は半角英字、以降は半角英数字・_・-を使ってください。既存名の変更・解除は元の名前を選択してください。',
'ALIAS_DESTINATION_CHANGED':'エイリアスの宛先が変わりました。送信先と手数料を確認し直してください。',
'EXTERNAL_MAX_LIMIT':'すべてのトークン口座を1回で送信できません。MAXは設定していません。数量を分けて指定してください。',
'EXTERNAL_MAX_UNAVAILABLE':'現在の費用ではMAXを確定できません。数量を指定するか、時間をおいて確認してください。'})

MESSAGES.update({'ALIAS_LIMIT':'エイリアスは1アカウントにつき1件です。登録済みの名前を変更・解除してください。',
 'ALIAS_COOLDOWN':'前回の登録・変更から10分経過するまでお待ちください。',
 'RESOURCE_COOLDOWN':'前回の書込みから60秒経過するまでお待ちください。',
 'RESOURCE_FEE_CHANGED':'書込み手数料が変更されました。新しい料金を確認してから署名してください。',
 'RESOURCE_FEE_RANGE':'リソース手数料は0〜0.9 NEECOです。'})

def format_fee(value,decimals):
    text=format_amount(value,decimals)
    return text.rstrip('0').rstrip('.') if '.' in text else text

MESSAGES.update({
 'BACKUP_MAINTENANCE':'計画バックアップ処理中です。完了まで操作せずにお待ちください。',
 'BACKUP_GAME_START_STOPPED':'計画バックアップ開始1時間前のため、新しいゲームは開始できません。',
 'MAINTENANCE_INVALID':'バックアップ予定の署名または内容を確認できません。',
 'MAINTENANCE_STALE':'バックアップ予定の時刻を再確認しています。',
 'RESOURCE_FEE_INVALID':'書き込み手数料の署名または内容を確認できません。',
 'NLSC_STORAGE_MIGRATING':'ゲームデータの保存先を切り替えています。完了までお待ちください。',
})
