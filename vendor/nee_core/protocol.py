# Client subset, 2026-12-18. Retained routines are unchanged.
"""Bounded JSON, domain-separated Ed25519, and durable local file writes."""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

MAX_INT = 2**63 - 1
ID = re.compile(r"[A-Za-z0-9_.:-]{1,96}\Z")

class CoreError(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code, self.status = code, status

def require(condition, code="INVALID_REQUEST", status=422):
    if not condition:
        raise CoreError(code, status)

def validate_json(value, depth=0):
    require(depth <= 20, "JSON_TOO_DEEP")
    if value is None or type(value) is bool:
        return
    if type(value) is int:
        require(-MAX_INT <= value <= MAX_INT, "INTEGER_RANGE")
    elif type(value) is str:
        require(len(value) <= 16384, "STRING_TOO_LONG")
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeError:
            raise CoreError("INVALID_UNICODE", 422) from None
    elif type(value) is list:
        for item in value:
            validate_json(item, depth + 1)
    elif type(value) is dict:
        for key, item in value.items():
            require(type(key) is str, "INVALID_KEY")
            validate_json(key, depth + 1)
            validate_json(item, depth + 1)
    else:
        raise CoreError("NON_CANONICAL_JSON", 422)

def canonical(value):
    validate_json(value)
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")

def decode(raw):
    def pairs(items):
        out = {}
        for key, value in items:
            require(key not in out, "DUPLICATE_JSON_KEY")
            out[key] = value
        return out
    try:
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda x: (_ for _ in ()).throw(CoreError("NON_CANONICAL_JSON", 422)))
    except (ValueError, UnicodeError):
        raise CoreError("INVALID_JSON", 422) from None
    validate_json(value)
    return value

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

def sign(key, domain, body):
    return key.sign(b"NEE-LIGHT-CHAIN/4/" + domain.encode("ascii") + b"\0" + canonical(body)).hex()

def verify(public, domain, body, signature):
    try:
        require(type(public) is str and len(public) == 64, "INVALID_SIGNATURE", 401)
        require(type(signature) is str and len(signature) == 128, "INVALID_SIGNATURE", 401)
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(bytes.fromhex(signature), b"NEE-LIGHT-CHAIN/4/" + domain.encode("ascii") + b"\0" + canonical(body))
    except (ValueError, InvalidSignature):
        raise CoreError("INVALID_SIGNATURE", 401) from None

def public_hex(key):
    return key.public_key().public_bytes_raw().hex()

def account_id(public):
    from .address import account_address
    return account_address(public)

def identifier(value):
    require(type(value) is str and ID.fullmatch(value) is not None, "INVALID_IDENTIFIER")
    return value

def amount(value, zero=False):
    require(type(value) is str and re.fullmatch(r"0|[1-9][0-9]{0,18}", value) is not None, "INVALID_AMOUNT")
    number = int(value)
    require((number >= 0 if zero else number > 0) and number <= MAX_INT, "INVALID_AMOUNT")
    return number

def exact(obj, keys):
    require(type(obj) is dict and set(obj) == set(keys), "INVALID_FIELDS")

def envelope(key, domain, body):
    return {"body": body, "signature": sign(key, domain, body)}

def check_envelope(public, domain, env):
    exact(env, ("body", "signature"))
    verify(public, domain, env["body"], env["signature"])
    return env["body"]

def atomic_write(path, raw, overwrite=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    require(overwrite or not path.exists(), "FILE_EXISTS")
    fd, temporary = tempfile.mkstemp(prefix=".nee-", dir=path.parent)
    try:
        os.chmod(temporary, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(temporary, path)
        else:
            # Exclusive installation, including when another process creates it.
            with path.open("xb") as stream:
                os.chmod(path, 0o600)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.unlink(temporary)
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def write_json(path, value, overwrite=True):
    atomic_write(path, canonical(value) + b"\n", overwrite)

def load_key(path):
    from .wallet import load_wallet_key
    return load_wallet_key(path)

def request_id(chain_id, actor, nonce):
    """One ID per actor nonce, including across checkpoint bootstrap/pruning."""
    require(type(nonce) is int and 1 <= nonce <= MAX_INT, "NONCE_INVALID")
    return digest({"chain_id": chain_id, "actor": actor, "nonce": nonce})[:32]
