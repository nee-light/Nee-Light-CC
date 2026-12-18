# Client subset, 2026-12-18. Retained routines are unchanged.
"""Pinned recovery scheme. 24 BIP39 English words, empty passphrase, SLIP-0010."""
import hashlib
import hmac
import re
import secrets
import unicodedata
from pathlib import Path
from mnemonic import Mnemonic
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .protocol import require, exact, decode, write_json

WALLET_SCHEME = "nee-bip39-slip10-ed25519-v1"
DERIVATION_PATH = "m/1313162563'/0'"
PATH_INDICES = (1313162563, 0)  # 0x4e454543 = ASCII NEEC; private namespace, not a SLIP-0044 coin assignment.
KEY_FORMAT = 2
_WORDS = Mnemonic("english")

def recovery_words(entropy):
    require(type(entropy) is bytes and len(entropy) == 32, "INVALID_RECOVERY_ENTROPY")
    return _WORDS.to_mnemonic(entropy)

def normalize_words(value):
    require(type(value) is str and len(value) <= 4096, "INVALID_RECOVERY_SEED")
    words = unicodedata.normalize("NFKD", value).lower().split()
    require(len(words) == 24, "RECOVERY_WORD_COUNT")
    phrase = " ".join(words)
    require(_WORDS.check(phrase), "INVALID_RECOVERY_SEED")
    return phrase

def recovery_entropy(value):
    return bytes(_WORDS.to_entropy(normalize_words(value)))

def slip10(seed, indices=PATH_INDICES):
    """SLIP-0010 Ed25519 hardened-only private key derivation."""
    require(type(seed) is bytes and 16 <= len(seed) <= 64, "INVALID_DERIVATION_SEED")
    value = hmac.new(b"ed25519 seed", seed, hashlib.sha512).digest()
    key, chain = value[:32], value[32:]
    for index in indices:
        require(type(index) is int and 0 <= index < 2**31, "INVALID_DERIVATION_PATH")
        value = hmac.new(chain, b"\0" + key + (index+2**31).to_bytes(4,"big"), hashlib.sha512).digest()
        key, chain = value[:32], value[32:]
    return key, chain

def key_from_entropy(entropy):
    # No implicit extra passphrase. These 24 words and the documented scheme
    # are sufficient to recover the same key without a server or chain data.
    seed = _WORDS.to_seed(recovery_words(entropy), passphrase="")
    raw, _ = slip10(seed)
    return Ed25519PrivateKey.from_private_bytes(raw)

def read_key_entropy(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(4097)
    require(len(raw) <= 4096, "INVALID_KEY_FILE")
    require(len(raw) != 32, "KEY_FORMAT_UNSUPPORTED")
    value = decode(raw)
    exact(value, ("format", "scheme", "derivation_path", "entropy"))
    require(value["format"] == KEY_FORMAT and type(value["format"]) is int and
            value["scheme"] == WALLET_SCHEME and value["derivation_path"] == DERIVATION_PATH,
            "KEY_FORMAT_UNSUPPORTED")
    require(type(value["entropy"]) is str and re.fullmatch(r"[0-9a-f]{64}", value["entropy"]), "INVALID_KEY_FILE")
    return bytes.fromhex(value["entropy"])

def load_wallet_key(path):
    return key_from_entropy(read_key_entropy(path))
