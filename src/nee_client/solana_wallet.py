"""Offline Solana keys. BIP39 (empty passphrase), SLIP10 m/44'/501'/0'/0'.

The vault is password-encrypted AND wrapped with Windows current-user DPAPI.
Portable backups contain only password-encrypted bytes, never DPAPI-only data.
Reviewed transaction signing and RPC submission are handled by external_sender.
"""
import base64,hashlib,hmac,json,secrets,unicodedata,re
from pathlib import Path
from mnemonic import Mnemonic
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from nee_core.protocol import require,CoreError,atomic_write,decode,write_json
from nee_core.wallet import slip10
from . import model,windows_crypto

PATH="m/44'/501'/0'/0'"
B58='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
MAGIC=b'NLC-SOLANA-VAULT-1\0'
BACKUP=b'NLC-SOLANA-BACKUP-1\0'
WORDS=Mnemonic('english')

def b58encode(raw):
    n=int.from_bytes(raw,'big');text=''
    while n:n,k=divmod(n,58);text=B58[k]+text
    return '1'*(len(raw)-len(raw.lstrip(b'\0')))+text

def b58decode(text):
    require(type(text) is str and 1<=len(text)<=100 and all(c in B58 for c in text),'SOLANA_KEY_INVALID')
    n=0
    for c in text:n=n*58+B58.index(c)
    return b'\0'*(len(text)-len(text.lstrip('1')))+n.to_bytes((n.bit_length()+7)//8,'big')

def public(raw):return Ed25519PrivateKey.from_private_bytes(raw).public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)

def normalize_seed(phrase):
    require(type(phrase) is str and len(phrase)<=4096,'INVALID_RECOVERY_SEED')
    phrase=unicodedata.normalize('NFKD',phrase).lower().strip()
    # Strip only explicit numbered-word pairs. Reject missing, duplicate or
    # out-of-order numbers instead of silently deriving another wallet.
    tokens=phrase.split();words=[];numbers=[]
    for token in tokens:
        match=re.fullmatch(r'(\d{1,2})[.)]([a-z]*)',token)
        if match:
            require(not numbers or len(words)==len(numbers),'INVALID_RECOVERY_SEED')
            numbers.append(int(match[1]))
            if match[2]:words.append(match[2])
        else:
            require(re.fullmatch('[a-z]+',token) is not None,'INVALID_RECOVERY_SEED');words.append(token)
    require(not numbers or numbers==list(range(1,len(words)+1)),'INVALID_RECOVERY_SEED')
    phrase=' '.join(words)
    require(len(words) in (12,24) and WORDS.check(phrase),'INVALID_RECOVERY_SEED')
    return phrase

def from_seed(phrase,index=0):
    require(type(phrase) is str and len(phrase)<=4096,'INVALID_RECOVERY_SEED')
    require(type(index) is int and 0<=index<5,'SOLANA_ACCOUNT_INVALID')
    phrase=normalize_seed(phrase)
    raw,_=slip10(WORDS.to_seed(phrase,passphrase=''),(44,501,index,0))
    return {'format':1,'chain':'solana','path':f"m/44'/501'/{index}'/0'",'mnemonic':phrase,'private':raw.hex(),'address':b58encode(public(raw))}

def generate():return from_seed(WORDS.to_mnemonic(secrets.token_bytes(32)))

def from_private(text):
    require(type(text) is str and len(text)<=4096,'SOLANA_KEY_INVALID')
    text=text.strip()
    if text.startswith('['):
        value=decode(text.encode());require(type(value) is list and len(value)==64 and all(type(x) is int and 0<=x<=255 for x in value),'SOLANA_KEY_INVALID');raw=bytes(value)
    else:raw=b58decode(text)
    require(len(raw)==64 and hmac.compare_digest(raw[32:],public(raw[:32])),'SOLANA_KEY_INVALID')
    return {'format':1,'chain':'solana','path':'imported-secret-key','mnemonic':None,'private':raw[:32].hex(),'address':b58encode(raw[32:])}

def validate(value):
    require(type(value) is dict and set(value)=={'format','chain','path','mnemonic','private','address'} and value['format']==1 and value['chain']=='solana','SOLANA_VAULT_INVALID')
    try:raw=bytes.fromhex(value['private']);require(len(raw)==32 and b58encode(public(raw))==value['address'],'SOLANA_VAULT_INVALID')
    except (ValueError,TypeError):raise CoreError('SOLANA_VAULT_INVALID') from None
    if value['mnemonic'] is not None:require(value==from_seed(value['mnemonic']),'SOLANA_VAULT_INVALID')
    else:require(value['path']=='imported-secret-key','SOLANA_VAULT_INVALID')
    return value

def path():return model.BASE/'external'/'solana'/'wallet.dpapi'

def derive(password,salt):
    require(type(password) is str and 8<=len(password)<=1024,'PASSWORD_TOO_SHORT')
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode('utf-8'))

def seal(value,password):
    validate(value);salt=secrets.token_bytes(16);nonce=secrets.token_bytes(12)
    return salt+nonce+AESGCM(derive(password,salt)).encrypt(nonce,json.dumps(value,separators=(',',':')).encode(),BACKUP)

def open_sealed(blob,password):
    require(type(blob) is bytes and 45<=len(blob)<=16384,'SOLANA_VAULT_INVALID')
    try:return validate(decode(AESGCM(derive(password,blob[:16])).decrypt(blob[16:28],blob[28:],BACKUP)))
    except CoreError:raise
    except Exception:raise CoreError('PASSWORD_OR_VAULT_INVALID') from None

def save(value,password):
    require(not path().exists(),'SOLANA_WALLET_EXISTS')
    atomic_write(path(),MAGIC+windows_crypto.protect(seal(value,password)),overwrite=False);record_backup(False)

def encrypted():
    p=path();require(p.stat().st_size<=32768,'SOLANA_VAULT_INVALID');blob=p.read_bytes();require(blob.startswith(MAGIC),'SOLANA_VAULT_INVALID')
    return windows_crypto.unprotect(blob[len(MAGIC):])

def unlock(password):return open_sealed(encrypted(),password)

def export_backup(destination,password):
    blob=encrypted();open_sealed(blob,password);require(not Path(destination).exists(),'FILE_EXISTS');atomic_write(Path(destination),BACKUP+blob,overwrite=False);record_backup(True,str(Path(destination).resolve()))

def read_backup(source,password):
    p=Path(source);require(p.stat().st_size<=32768,'SOLANA_VAULT_INVALID');blob=p.read_bytes();require(blob.startswith(BACKUP),'SOLANA_VAULT_INVALID')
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
        p=path().with_name('backup-state.json');require(p.stat().st_size<=16384,'SOLANA_VAULT_INVALID');value=decode(p.read_bytes());require(type(value) is dict,'SOLANA_VAULT_INVALID')
        require(value.get('key_id')==fingerprint() and type(value.get('saved')) is bool,'SOLANA_VAULT_INVALID')
        return 'バックアップ保存済み'+('\n'+str(value.get('filename','')) if value['saved'] else '') if value['saved'] else 'バックアップ未保存'
    except (OSError,CoreError,ValueError,TypeError):return 'バックアップ保存状態: 未確認（旧版の保存済みファイルも引き続き使えます）' if path().exists() else 'バックアップ未保存'
