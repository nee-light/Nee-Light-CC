"""Client-side helpers. Core receives ciphertext only, never recovery words/keys.

SealedBox uses libsodium; the enclosing Ed25519 command authenticates its author.
Address derivation and the 24-word recovery scheme are unchanged.
"""
import base64
from nacl.public import SealedBox
from nacl.signing import SigningKey, VerifyKey
from .protocol import require, account_id

def encrypt(text, public_keys):
    require(type(text) is str and len(text.encode('utf-8')) <= 4096, 'RESOURCE_PAYLOAD_INVALID')
    require(type(public_keys) is list and 1 <= len(public_keys) <= 8, 'RESOURCE_RECIPIENTS_INVALID')
    return {account_id(public): base64.b64encode(SealedBox(VerifyKey(bytes.fromhex(public)).to_curve25519_public_key()).encrypt(text.encode('utf-8'))).decode('ascii') for public in public_keys}

def decrypt(boxes, key):
    seed = key.private_bytes_raw()
    address = account_id(key.public_key().public_bytes_raw().hex())
    return SealedBox(SigningKey(seed).to_curve25519_private_key()).decrypt(base64.b64decode(boxes[address], validate=True)).decode('utf-8')
