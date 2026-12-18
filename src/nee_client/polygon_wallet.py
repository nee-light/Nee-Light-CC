"""Offline Polygon BIP39/BIP32 keys: m/44'/60'/0'/0/n, n=0..4.

RPC submission and reviewed signing are handled by external_sender. Backups are password
protected; local storage additionally uses Windows current-user DPAPI.
"""
import hashlib,json,secrets,re
from pathlib import Path
from mnemonic import Mnemonic
from bip32 import BIP32
from coincurve import PrivateKey
from Crypto.Hash import keccak
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from nee_core.protocol import require,CoreError,atomic_write,decode,write_json
from . import model,windows_crypto
from .solana_wallet import normalize_seed

PATH="m/44'/60'/0'/0/0"
MAGIC=b'NLC-POLYGON-VAULT-1\0'
BACKUP=b'NLC-POLYGON-BACKUP-1\0'
WORDS=Mnemonic('english')
ORDER=0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141

def checksum_address(raw):
    require(type(raw) is bytes and len(raw)==20,'POLYGON_KEY_INVALID')
    text=raw.hex();digest=keccak.new(digest_bits=256,data=text.encode('ascii')).hexdigest()
    return '0x'+''.join(c.upper() if int(digest[i],16)>=8 else c for i,c in enumerate(text))

def public(raw):
    require(type(raw) is bytes and len(raw)==32 and 0<int.from_bytes(raw,'big')<ORDER,'POLYGON_KEY_INVALID')
    return PrivateKey(raw).public_key.format(compressed=False)[1:]

def address(raw):return checksum_address(keccak.new(digest_bits=256,data=public(raw)).digest()[-20:])

def from_seed(phrase,index=0):
    require(type(index) is int and 0<=index<5,'POLYGON_ACCOUNT_INVALID')
    phrase=normalize_seed(phrase);path=f"m/44'/60'/0'/0/{index}"
    raw=BIP32.from_seed(WORDS.to_seed(phrase,passphrase='')).get_privkey_from_path(path)
    return {'format':1,'chain':'polygon','path':path,'mnemonic':phrase,'private':raw.hex(),'address':address(raw)}

def generate():return from_seed(WORDS.to_mnemonic(secrets.token_bytes(32)))

def from_private(text):
    require(type(text) is str and len(text)<=4096,'POLYGON_KEY_INVALID')
    text=text.strip()
    if text.startswith(('0x','0X')):text=text[2:]
    require(re.fullmatch('[0-9a-fA-F]{64}',text) is not None,'POLYGON_KEY_INVALID')
    raw=bytes.fromhex(text)
    return {'format':1,'chain':'polygon','path':'imported-secret-key','mnemonic':None,'private':raw.hex(),'address':address(raw)}

def validate(value):
    require(type(value) is dict and set(value)=={'format','chain','path','mnemonic','private','address'} and type(value['format']) is int and value['format']==1 and value['chain']=='polygon','POLYGON_VAULT_INVALID')
    try:
        require(type(value['private']) is str and re.fullmatch('[0-9a-f]{64}',value['private']) is not None,'POLYGON_VAULT_INVALID')
        raw=bytes.fromhex(value['private']);require(address(raw)==value['address'],'POLYGON_VAULT_INVALID')
        if value['mnemonic'] is not None:require(value==from_seed(value['mnemonic']),'POLYGON_VAULT_INVALID')
        else:require(value['path']=='imported-secret-key','POLYGON_VAULT_INVALID')
    except (ValueError,TypeError,CoreError):raise CoreError('POLYGON_VAULT_INVALID') from None
    return value

def path():return model.BASE/'external'/'polygon'/'wallet.dpapi'

def derive(password,salt):
    require(type(password) is str and 8<=len(password)<=1024,'PASSWORD_TOO_SHORT')
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode('utf-8'))

def seal(value,password):
    validate(value);salt=secrets.token_bytes(16);nonce=secrets.token_bytes(12)
    return salt+nonce+AESGCM(derive(password,salt)).encrypt(nonce,json.dumps(value,separators=(',',':')).encode(),BACKUP)

def open_sealed(blob,password):
    require(type(blob) is bytes and 45<=len(blob)<=16384,'POLYGON_VAULT_INVALID')
    try:return validate(decode(AESGCM(derive(password,blob[:16])).decrypt(blob[16:28],blob[28:],BACKUP)))
    except CoreError:raise
    except Exception:raise CoreError('PASSWORD_OR_VAULT_INVALID') from None

def save(value,password):
    require(not path().exists(),'POLYGON_WALLET_EXISTS')
    atomic_write(path(),MAGIC+windows_crypto.protect(seal(value,password)),overwrite=False);record_backup(False)

def encrypted():
    p=path();require(p.stat().st_size<=32768,'POLYGON_VAULT_INVALID');blob=p.read_bytes();require(blob.startswith(MAGIC),'POLYGON_VAULT_INVALID')
    return windows_crypto.unprotect(blob[len(MAGIC):])

def unlock(password):return open_sealed(encrypted(),password)

def export_backup(destination,password):
    blob=encrypted();open_sealed(blob,password);require(not Path(destination).exists(),'FILE_EXISTS');atomic_write(Path(destination),BACKUP+blob,overwrite=False);record_backup(True,str(Path(destination).resolve()))

def read_backup(source,password):
    p=Path(source);require(p.stat().st_size<=32768,'POLYGON_VAULT_INVALID');blob=p.read_bytes();require(blob.startswith(BACKUP),'POLYGON_VAULT_INVALID')
    return open_sealed(blob[len(BACKUP):],password)


def public_accounts(value):
    validate(value)
    if value['mnemonic'] is None:return [value['address']]
    return [from_seed(value['mnemonic'],i)['address'] for i in range(5)]

def fingerprint():
    return hashlib.sha256(path().read_bytes()).hexdigest() if path().exists() else ''


def record_backup(saved,filename=''):
    try:write_json(path().with_name('backup-state.json'),{'key_id':fingerprint(),'saved':saved,'filename':filename})
    except OSError:pass

def backup_summary():
    try:
        p=path().with_name('backup-state.json');require(p.stat().st_size<=16384,'POLYGON_VAULT_INVALID');value=decode(p.read_bytes());require(type(value) is dict,'POLYGON_VAULT_INVALID')
        require(value.get('key_id')==fingerprint() and type(value.get('saved')) is bool,'POLYGON_VAULT_INVALID')
        return 'バックアップ保存済み'+('\n'+str(value.get('filename','')) if value['saved'] else '') if value['saved'] else 'バックアップ未保存'
    except (OSError,CoreError,ValueError,TypeError):return 'バックアップ保存状態: 未確認（旧版の保存済みファイルも引き続き使えます）' if path().exists() else 'バックアップ未保存'
