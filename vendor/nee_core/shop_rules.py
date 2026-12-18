# Client subset, 2026-12-18. Retained routines are unchanged.
"""Public purchase parameters and proof verification."""
import re
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from .protocol import require, exact, amount, canonical, CoreError, identifier

MAIN = "nee-production-312b77802a6d4c06"
ASSETS = {
    "NTT": dict(network="polygon-mainnet", rate=8, choices=[20,100,200,400,600,1000],
                token_id="0x4f274a7da3f8a6019c00a32e929d5f2886f1ac1f",
                recipient="0xbbb43e7f886e0f1a558841efd75a6abab57fb5c9"),
    "NEET": dict(network="solana-mainnet", rate=32, choices=[5,25,50,100,150,250],
                 token_id="F5LqvQjj6znWSJ6HXDXvV3HEDqrCzUuu4eNN6tEApump",
                 recipient="PDsayydtMNJiCWJZzUorQzSaHfLXibGzgciDsNrBBgb")
}
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def proof_message(actor, data):
    return b"NEECO purchase v1\0" + canonical([MAIN, actor, {k:v for k,v in data.items() if k!="proof"}])


def decode58(text, length):
    require(type(text) is str and length <= len(text) <= length*2, 'INVALID_SOURCE')
    n = 0
    for char in text:
        require(char in ALPHABET, 'INVALID_SOURCE')
        n = n*58 + ALPHABET.index(char)
    raw = b'\0'*(len(text)-len(text.lstrip("1"))) + n.to_bytes((n.bit_length()+7)//8, "big")
    require(len(raw)==length, 'INVALID_SOURCE')
    return raw


def verify_source(actor, data):
    # Proof binds the external signer to the NEECO account, order and exact Tx.
    src, tx, proof = data['source_address'], data['txid'], data['proof']
    require(type(proof) is str and len(proof)<=280 and type(tx) is str and type(src) is str,
            'INVALID_SOURCE')
    require(src != ASSETS[data['asset']]['recipient'], 'INVALID_SOURCE')
    msg = proof_message(actor, data)
    try:
        if data['asset']=='NTT':
            from Crypto.Hash import keccak
            require(re.fullmatch('0x[0-9a-f]{64}',tx) and re.fullmatch('0x[0-9a-f]{40}',src),
                    'INVALID_SOURCE')
            raw = bytes.fromhex(proof)
            require(raw[:1]==b'\x04' and len(raw)>65, 'INVALID_SOURCE')
            public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(),raw[:65])
            require('0x'+keccak.new(digest_bits=256,data=raw[1:65]).hexdigest()[-40:]==src,
                    'INVALID_SOURCE')
            public.verify(raw[65:],msg,ec.ECDSA(hashes.SHA256()))
        else:
            decode58(tx,64)
            public = ed25519.Ed25519PublicKey.from_public_bytes(decode58(src,32))
            public.verify(bytes.fromhex(proof),msg)
    except (ValueError,InvalidSignature):
        raise CoreError('INVALID_SOURCE',403) from None
