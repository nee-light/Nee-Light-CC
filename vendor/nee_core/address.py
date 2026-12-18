"""Nee account addresses: HRP 2x, version 0, SHA-256 public key, Bech32m."""
import hashlib
import re
from .protocol import require

ADDRESS_SCHEME = "nee-bech32m-v1"
HRP = "2x"
VERSION = 0
CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
BECH32M = 0x2bc830a3

def polymod(values):
    generators = (0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3)
    check = 1
    for value in values:
        top = check >> 25
        check = ((check & 0x1ffffff) << 5) ^ value
        for i, generator in enumerate(generators):
            if (top >> i) & 1:
                check ^= generator
    return check

def expand(hrp):
    return [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]

def convert_bits(values, from_bits, to_bits, pad):
    accumulator = bits = 0
    output = []
    mask = (1 << to_bits)-1
    for value in values:
        require(type(value) is int and 0 <= value < (1 << from_bits), "INVALID_ADDRESS")
        accumulator = ((accumulator << from_bits) | value) & ((1 << (from_bits+to_bits-1))-1)
        bits += from_bits
        while bits >= to_bits:
            bits -= to_bits
            output.append((accumulator >> bits) & mask)
    if pad:
        if bits:
            output.append((accumulator << (to_bits-bits)) & mask)
    else:
        require(bits < from_bits and ((accumulator << (to_bits-bits)) & mask) == 0, "INVALID_ADDRESS")
    return output

def encode(hrp, data):
    checksum = polymod(expand(hrp) + data + [0]*6) ^ BECH32M
    return hrp + "1" + "".join(CHARSET[v] for v in data + [(checksum >> (5*(5-i))) & 31 for i in range(6)])

def decode_bech32m(value):
    require(type(value) is str and 8 <= len(value) <= 90 and
            all(33 <= ord(c) <= 126 for c in value), "INVALID_ADDRESS")
    require(value == value.lower() or value == value.upper(), "INVALID_ADDRESS")
    value = value.lower()
    separator = value.rfind("1")
    require(separator >= 1 and separator+7 <= len(value), "INVALID_ADDRESS")
    hrp, encoded = value[:separator], value[separator+1:]
    require(all(c in CHARSET for c in encoded), "INVALID_ADDRESS")
    data = [CHARSET.index(c) for c in encoded]
    require(polymod(expand(hrp) + data) == BECH32M, "INVALID_ADDRESS")
    return hrp, data[:-6]

def account_address(public):
    require(type(public) is str and re.fullmatch(r"[0-9a-f]{64}", public) is not None, "INVALID_PUBLIC_KEY")
    payload = hashlib.sha256(bytes.fromhex(public)).digest()
    return encode(HRP, [VERSION] + convert_bits(payload, 8, 5, True))

def address_payload(value):
    # Consensus and API use one canonical lowercase representation.
    require(type(value) is str and value == value.lower() and len(value) == 62, "INVALID_ADDRESS")
    hrp, data = decode_bech32m(value)
    require(hrp == HRP and len(data) == 53 and data[0] == VERSION, "INVALID_ADDRESS")
    raw = bytes(convert_bits(data[1:], 5, 8, False))
    require(len(raw) == 32, "INVALID_ADDRESS")
    return raw
